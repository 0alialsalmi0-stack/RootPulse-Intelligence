"""Evidence-gated daily irrigation advisory calculations.

Implements a transparent single-Kc FAO-56 root-zone balance. The engine can
return an indicative calculation from reference/forecast inputs, but it only
releases an operational instruction when every critical input is supported by
field measurement or local validation. Raw rainfall is never accepted as
effective rainfall.
"""
from __future__ import annotations

import math


FAO56_REV1_2025 = "FAO56_REV1_2025"


class IrrigationAdvisoryError(ValueError):
    """Raised when an advisory input is invalid or scientifically ambiguous."""


def _number(value, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise IrrigationAdvisoryError(f"{name} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise IrrigationAdvisoryError(f"{name} must be numeric.") from exc
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise IrrigationAdvisoryError(
            f"{name} must be finite and between {minimum} and {maximum}."
        )
    return result


def _required_source(source_ids: dict, key: str) -> str:
    value = source_ids.get(key)
    if not isinstance(value, str) or not value.strip():
        raise IrrigationAdvisoryError(f"source_ids.{key} is required.")
    return value.strip()


def calculate_daily_irrigation_advisory(payload: dict) -> dict:
    """Calculate one daily root-zone step and gate operational instructions.

    Depths are mm, root/soil depths are m, area is ha, and flow is m3/hour.
    effective_rainfall_mm must already be a measured or locally validated
    effective amount; raw precipitation is rejected by the evidence enum.
    """
    if not isinstance(payload, dict):
        raise IrrigationAdvisoryError("Payload must be an object.")

    et0 = _number(payload.get("et0_mm_day"), "et0_mm_day", 0.0, 25.0)
    kc = _number(payload.get("kc"), "kc", 0.0, 2.5)
    p_table = _number(payload.get("p_at_et0_5"), "p_at_et0_5", 0.1, 0.8)
    fc = _number(payload.get("field_capacity"), "field_capacity", 0.0, 1.0)
    wp = _number(payload.get("wilting_point"), "wilting_point", 0.0, 1.0)
    if fc <= wp:
        raise IrrigationAdvisoryError("field_capacity must exceed wilting_point.")

    root_depth = _number(payload.get("effective_root_depth_m"), "effective_root_depth_m", 0.05, 5.0)
    soil_depth = _number(payload.get("effective_soil_depth_m"), "effective_soil_depth_m", 0.05, 10.0)
    if root_depth > soil_depth:
        raise IrrigationAdvisoryError("Effective root depth cannot exceed effective soil depth.")

    area = _number(payload.get("field_area_ha"), "field_area_ha", 0.0001, 100000.0)
    previous_depletion = _number(payload.get("previous_depletion_mm"), "previous_depletion_mm", 0.0, 1000.0)
    effective_rain = _number(payload.get("effective_rainfall_mm"), "effective_rainfall_mm", 0.0, 500.0)
    net_irrigation_applied = _number(payload.get("net_irrigation_applied_mm", 0.0), "net_irrigation_applied_mm", 0.0, 500.0)
    efficiency = _number(payload.get("application_efficiency"), "application_efficiency", 0.05, 1.0)
    infiltration = _number(payload.get("infiltration_rate_mm_hour"), "infiltration_rate_mm_hour", 0.01, 500.0)
    application_rate = _number(payload.get("application_rate_mm_hour"), "application_rate_mm_hour", 0.01, 500.0)

    taw = 1000.0 * (fc - wp) * root_depth
    if previous_depletion > taw:
        raise IrrigationAdvisoryError("previous_depletion_mm cannot exceed TAW.")

    etc_potential = et0 * kc
    p_adjusted = min(0.8, max(0.1, p_table + 0.04 * (5.0 - etc_potential)))
    raw = p_adjusted * taw

    # FAO-56 single-Kc approximation: ETc_act = Ks * Kc * ET0.
    if previous_depletion <= raw:
        ks = 1.0
    else:
        denominator = (1.0 - p_adjusted) * taw
        ks = 0.0 if denominator <= 0 else min(
            1.0,
            max(0.0, (taw - previous_depletion) / denominator),
        )
    etc_actual = ks * etc_potential

    unbounded_depletion = (
        previous_depletion
        + etc_actual
        - effective_rain
        - net_irrigation_applied
    )
    excess_water = max(0.0, -unbounded_depletion)
    depletion = min(taw, max(0.0, unbounded_depletion))
    water_above_root_zone_capacity = max(0.0, unbounded_depletion - taw)

    irrigation_triggered = depletion >= raw
    net_refill = depletion if irrigation_triggered else 0.0
    gross_depth = net_refill / efficiency
    net_volume = net_refill * area * 10.0
    gross_volume = gross_depth * area * 10.0

    application_rate_compatible = application_rate <= infiltration
    reasons = []
    quality = payload.get("evidence_quality") or {}
    if not isinstance(quality, dict):
        raise IrrigationAdvisoryError("evidence_quality must be an object.")

    required_quality = {
        "et0": {"FIELD_MEASURED", "LOCALLY_VALIDATED"},
        "kc": {"LOCALLY_VALIDATED"},
        "soil_water": {"LAB_MEASURED", "FIELD_MEASURED"},
        "root_depth": {"FIELD_MEASURED", "LOCALLY_VALIDATED"},
        "initial_depletion": {"FIELD_MEASURED", "CONTINUOUS_BALANCE_TRACKED"},
        "effective_rainfall": {"MEASURED_EFFECTIVE", "LOCALLY_VALIDATED_EFFECTIVE"},
        "field_area": {"SURVEYED", "GEODESICALLY_VALIDATED"},
        "application_efficiency": {"FIELD_MEASURED", "LOCALLY_VALIDATED"},
        "infiltration_rate": {"FIELD_MEASURED", "LOCALLY_VALIDATED"},
        "application_rate": {"FIELD_MEASURED", "LOCALLY_VALIDATED"},
        "salinity": {"ASSESSED", "NOT_RELEVANT"},
        "drainage": {"ADEQUATE_ASSESSED"},
    }
    for key, accepted in required_quality.items():
        value = quality.get(key)
        if value not in accepted:
            reasons.append(f"{key}_evidence_not_operationally_valid")

    if payload.get("freshness") != "FRESH":
        reasons.append("weather_or_input_freshness_not_fresh")
    if not application_rate_compatible:
        reasons.append("application_rate_exceeds_measured_infiltration_rate")

    source_ids = payload.get("source_ids") or {}
    if not isinstance(source_ids, dict):
        raise IrrigationAdvisoryError("source_ids must be an object.")
    required_sources = [
        "et0", "crop_coefficient", "soil", "root_depth",
        "initial_depletion", "effective_rainfall", "field_area",
        "irrigation_system", "salinity", "drainage",
    ]
    normalized_sources = {
        key: _required_source(source_ids, key) for key in required_sources
    }

    flow = payload.get("total_flow_rate_m3_hour")
    flow_quality = quality.get("flow_rate")
    runtime_available = False
    runtime_hours = None
    if flow is not None:
        flow = _number(flow, "total_flow_rate_m3_hour", 0.01, 1000000.0)
        if flow_quality in {"FIELD_MEASURED", "LOCALLY_VALIDATED"}:
            runtime_available = True
            runtime_hours = gross_volume / flow

    operational = not reasons
    if operational and irrigation_triggered:
        status = "IRRIGATION_REQUIRED"
        instruction = (
            "Irrigate using the calculated gross depth and volume; "
            "verify field distribution during application."
        )
    elif operational:
        status = "NO_IRRIGATION_REQUIRED"
        instruction = "No irrigation is triggered by this daily root-zone balance."
    else:
        status = "BLOCKED_BY_EVIDENCE"
        instruction = None

    return {
        "model": "ROOTPULSE_FAO56_DAILY_SINGLE_KC_V1",
        "reference_method": FAO56_REV1_2025,
        "operational_recommendation_allowed": operational,
        "recommendation_status": status,
        "instruction": instruction,
        "blocking_reasons": reasons,
        "units": {
            "water_depth": "mm",
            "area": "ha",
            "volume": "m3",
            "flow": "m3/hour",
            "duration": "hour",
        },
        "crop_water": {
            "et0_mm_day": et0,
            "kc": kc,
            "etc_potential_mm_day": etc_potential,
            "ks_water_stress": ks,
            "etc_actual_mm_day": etc_actual,
        },
        "root_zone": {
            "total_available_water_mm": taw,
            "adjusted_depletion_fraction_p": p_adjusted,
            "readily_available_water_mm": raw,
            "previous_depletion_mm": previous_depletion,
            "end_of_day_depletion_mm": depletion,
            "water_above_field_capacity_mm": excess_water,
            "unmet_root_zone_demand_mm": water_above_root_zone_capacity,
            "irrigation_triggered": irrigation_triggered,
        },
        "irrigation": {
            "net_refill_depth_mm": net_refill,
            "gross_application_depth_mm": gross_depth,
            "net_volume_m3": net_volume,
            "gross_volume_m3": gross_volume,
            "application_efficiency": efficiency,
            "application_rate_mm_hour": application_rate,
            "infiltration_rate_mm_hour": infiltration,
            "application_rate_compatible": application_rate_compatible,
            "runtime_available": runtime_available and operational,
            "runtime_hours": runtime_hours if runtime_available and operational else None,
        },
        "provenance": {
            "source_ids": normalized_sources,
            "evidence_quality": quality,
            "freshness": payload.get("freshness"),
        },
        "limitations": [
            "Single-Kc daily approximation; it does not separate soil evaporation from crop transpiration.",
            "Effective rainfall must be measured or locally validated; raw rainfall is not accepted.",
            "No salinity leaching requirement is calculated.",
            "No capillary rise, runoff routing, or detailed deep-percolation model is included.",
            "Operational release requires all evidence gates and local agronomic approval.",
        ],
    }
