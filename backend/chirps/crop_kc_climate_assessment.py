"""Build non-operational climate-adjusted Kc reference envelopes.

Only complete, stage-specific ERA5 daily RHmin and wind means are eligible.
Crop height and tabulated Kc remain versioned FAO reference ranges, not
measured field properties. No irrigation instruction is released here.
"""
from __future__ import annotations

import math
from typing import Any

from crop_reference_catalog import CropReferenceError, load_crop_catalog
from fao56_kc_adjustment import (
    Fao56KcAdjustmentError,
    adjust_fao56_stage_kc_for_climate,
)


class CropKcClimateAssessmentError(ValueError):
    """Invalid crop reference or stage climate evidence."""


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise CropKcClimateAssessmentError(f"{label} cannot be boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CropKcClimateAssessmentError(f"{label} must be numeric.") from exc
    if not math.isfinite(number):
        raise CropKcClimateAssessmentError(f"{label} must be finite.")
    return number


def _parameter_range(value: Any, label: str) -> tuple[float, float]:
    if value is None or isinstance(value, bool):
        raise CropKcClimateAssessmentError(f"{label} is missing or invalid.")
    if isinstance(value, (int, float)):
        low = high = _finite_number(value, label)
    elif isinstance(value, dict):
        if value.get("value") is not None:
            low = high = _finite_number(value["value"], f"{label}.value")
        elif isinstance(value.get("range"), (list, tuple)) and len(value["range"]) == 2:
            low = _finite_number(value["range"][0], f"{label}.range[0]")
            high = _finite_number(value["range"][1], f"{label}.range[1]")
        elif isinstance(value.get("range"), dict):
            low = _finite_number(value["range"].get("min"), f"{label}.range.min")
            high = _finite_number(value["range"].get("max"), f"{label}.range.max")
        elif isinstance(value.get("values"), list) and value["values"]:
            numbers = [
                _finite_number(item, f"{label}.values[{index}]")
                for index, item in enumerate(value["values"])
            ]
            low, high = min(numbers), max(numbers)
        else:
            low = _finite_number(value.get("min"), f"{label}.min")
            high = _finite_number(value.get("max"), f"{label}.max")
    else:
        raise CropKcClimateAssessmentError(f"{label} has an unsupported reference shape.")

    if low > high:
        raise CropKcClimateAssessmentError(f"{label} bounds must be ordered.")
    return low, high


def _crop_reference(crop_code: str) -> tuple[dict, dict] | None:
    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise CropKcClimateAssessmentError(
            "The versioned FAO crop reference catalogue is unavailable."
        ) from exc
    if (
        catalog.get("catalog_id") != "ROOTPULSE_FAO56_REV1_2025_REFERENCE"
        or catalog.get("status") != "REFERENCE_ONLY_NOT_LOCALLY_CALIBRATED"
        or catalog.get("operational_use_allowed") is not False
    ):
        raise CropKcClimateAssessmentError(
            "The FAO-56 Revised Edition 2025 crop reference identity or status is unsupported."
        )
    crop = next(
        (
            item for item in catalog.get("crops", [])
            if item.get("code") == crop_code
        ),
        None,
    )
    return None if crop is None else (catalog, crop)


def _aggregate_crop_parameters(crop: dict) -> dict:
    scenarios = crop.get("management_scenarios") or []
    variants = scenarios or [crop]
    heights = []
    kc_mid_values = []
    kc_end_values = []
    scenario_ids = []

    for index, variant in enumerate(variants):
        scenario_id = variant.get("id") if scenarios else "crop_reference"
        scenario_ids.append(scenario_id)
        height = variant.get("crop_height_m", crop.get("crop_height_m"))
        kc_mid = variant.get("kc_mid", crop.get("kc_mid"))
        kc_end = variant.get("kc_end", crop.get("kc_end"))
        if height is None or kc_mid is None or kc_end is None:
            raise CropKcClimateAssessmentError(
                f"Reference height, Kc_mid or Kc_end is unavailable for scenario {scenario_id}."
            )
        heights.append(_parameter_range(height, f"{scenario_id}.height"))
        kc_mid_values.append(_parameter_range(kc_mid, f"{scenario_id}.kc_mid"))
        kc_end_values.append(_parameter_range(kc_end, f"{scenario_id}.kc_end"))

    return {
        "height_m": {
            "min": min(item[0] for item in heights),
            "max": max(item[1] for item in heights),
        },
        "kc_mid": {
            "min": min(item[0] for item in kc_mid_values),
            "max": max(item[1] for item in kc_mid_values),
        },
        "kc_end": {
            "min": min(item[0] for item in kc_end_values),
            "max": max(item[1] for item in kc_end_values),
        },
        "management_scenario_ids": scenario_ids,
        "management_scenarios_aggregated": bool(scenarios),
        "range_semantics": (
            "INDEPENDENT_CROSS_PRODUCT_ENVELOPE_ACROSS_REFERENCE_SCENARIOS"
            if scenarios else "SINGLE_CROP_REFERENCE_RANGE"
        ),
    }


def _complete_stage_means(
    stage_context: dict | None,
    expected_stage_code: str,
) -> dict | None:
    if not isinstance(stage_context, dict):
        return None
    if stage_context.get("status") != "COMPLETE_STAGE_PERIOD":
        return None
    if (
        stage_context.get("stage_code") != expected_stage_code
        or stage_context.get("source_id") != "open_meteo_era5_seamless_reanalysis"
        or stage_context.get("evidence_class") != "MODEL_ESTIMATE"
        or stage_context.get("operational_use_allowed") is not False
    ):
        return None
    period = stage_context.get("stage_period")
    if not isinstance(period, dict):
        return None
    valid_days = period.get("valid_day_count")
    expected_days = period.get("expected_observed_day_count")
    coverage = period.get("coverage_fraction")
    if (
        isinstance(valid_days, bool) or not isinstance(valid_days, int)
        or valid_days <= 0 or isinstance(expected_days, bool)
        or not isinstance(expected_days, int) or expected_days != valid_days
        or isinstance(coverage, bool) or not isinstance(coverage, (int, float))
        or not math.isfinite(float(coverage)) or abs(float(coverage) - 1.0) > 1e-9
    ):
        return None
    means = stage_context.get("stage_mean_inputs")
    if not isinstance(means, dict):
        return None
    humidity = means.get("relative_humidity_2m_min_stage_mean_percent")
    wind = means.get("wind_speed_10m_mean_stage_mean_m_s")
    for value, label, low, high in (
        (humidity, "stage RHmin", 0.0, 100.0),
        (wind, "stage mean 10 m wind", 0.0, 100.0),
    ):
        if isinstance(value, bool):
            raise CropKcClimateAssessmentError(f"{label} cannot be boolean.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise CropKcClimateAssessmentError(f"{label} is missing or non-numeric.") from exc
        if not math.isfinite(number) or not low <= number <= high:
            raise CropKcClimateAssessmentError(f"{label} is outside its valid range.")
    return {
        "stage_code": expected_stage_code,
        "rhmin": float(humidity),
        "wind10": float(wind),
        "stage_period": stage_context.get("stage_period"),
        "valid_day_count": means.get("valid_day_count"),
        "source_id": stage_context.get("source_id"),
        "evidence_class": stage_context.get("evidence_class"),
        "attribution": stage_context.get("attribution"),
        "data_license": stage_context.get("data_license"),
        "grid_cell": stage_context.get("grid_cell"),
    }


def assess_climate_adjusted_crop_coefficients(
    crop_code: str,
    stage_climate_context: dict | None,
) -> dict:
    """Assess FAO-56 Kc climate adjustments from complete mid/late stage means."""
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropKcClimateAssessmentError("crop_code is required.")
    code = crop_code.strip().upper()
    base = {
        "crop_code": code,
        "status": "NOT_READY",
        "catalog_id": None,
        "catalog_version": None,
        "crop_reference_sources": [],
        "reference_parameters": None,
        "adjustment": None,
        "mid_season_status": "NOT_READY",
        "late_season_status": "NOT_READY",
        "operational_use_allowed": False,
        "reference_only": True,
        "locally_calibrated": False,
    }

    reference = _crop_reference(code)
    if reference is None:
        return {
            **base,
            "status": "UNSUPPORTED_CROP",
            "reason": "CROP_NOT_IN_VERSIONED_FAO_REFERENCE_CATALOGUE",
        }
    catalog, crop = reference
    try:
        parameters = _aggregate_crop_parameters(crop)
    except CropKcClimateAssessmentError as exc:
        return {
            **base,
            "status": "REFERENCE_PARAMETERS_INCOMPLETE",
            "catalog_id": catalog.get("catalog_id"),
            "catalog_version": catalog.get("schema_version"),
            "crop_reference_sources": crop.get("sources", []),
            "reason": str(exc),
        }

    mid_stage_context = (stage_climate_context or {}).get("mid_season")
    late_stage_context = (stage_climate_context or {}).get("late_season")
    mid = _complete_stage_means(mid_stage_context, "MID_SEASON")
    late = _complete_stage_means(late_stage_context, "LATE_SEASON")
    if mid is None:
        return {
            **base,
            "status": "MID_SEASON_CLIMATE_NOT_COMPLETE",
            "catalog_id": catalog.get("catalog_id"),
            "catalog_version": catalog.get("schema_version"),
            "crop_reference_sources": crop.get("sources", []),
            "reference_parameters": parameters,
            "mid_season_status": (
                "PROVENANCE_NOT_USABLE"
                if isinstance(mid_stage_context, dict)
                and mid_stage_context.get("status") == "COMPLETE_STAGE_PERIOD"
                and _complete_stage_means(mid_stage_context, "MID_SEASON") is None
                else mid_stage_context.get("status")
                if isinstance(mid_stage_context, dict)
                else "UNAVAILABLE"
            ),
            "late_season_status": (
                late_stage_context.get("status")
                if isinstance(late_stage_context, dict)
                else "UNAVAILABLE"
            ),
            "reason": "KCMID_REQUIRES_COMPLETE_MID_SEASON_CLIMATE_MEAN_FROM_VALIDATED_ERA5_EVIDENCE",
        }

    height = parameters["height_m"]
    mid_height_valid = 0.1 < height["min"] <= height["max"] < 10.0
    if not mid_height_valid:
        return {
            **base,
            "status": "CROP_HEIGHT_REFERENCE_OUTSIDE_KCMID_DOMAIN",
            "catalog_id": catalog.get("catalog_id"),
            "catalog_version": catalog.get("schema_version"),
            "crop_reference_sources": crop.get("sources", []),
            "reference_parameters": parameters,
            "mid_season_status": "HEIGHT_REFERENCE_NOT_WITHIN_FAO56_REV1_2025_EQ_6_16_DOMAIN",
            "late_season_status": (
                "WAITING_FOR_COMPLETE_STAGE_CLIMATE"
                if late is None else "NOT_EVALUATED"
            ),
            "reason": "ALL_MANAGEMENT_HEIGHT_SCENARIOS_MUST_FIT_0_1_TO_10_M_FOR_KCMID",
        }

    late_height_valid = 0.1 <= height["min"] <= height["max"] <= 15.0
    late_inputs = late if late is not None and late_height_valid else None
    try:
        adjustment = adjust_fao56_stage_kc_for_climate(
            kc_mid_tab=parameters["kc_mid"],
            kc_end_tab=parameters["kc_end"],
            mid_season_crop_height_m=height,
            mid_season_wind_speed_10m_mean_m_s=mid["wind10"],
            mid_season_relative_humidity_2m_min_percent=mid["rhmin"],
            late_season_crop_height_m=height if late_inputs else None,
            late_season_wind_speed_10m_mean_m_s=late_inputs["wind10"] if late_inputs else None,
            late_season_relative_humidity_2m_min_percent=late_inputs["rhmin"] if late_inputs else None,
        )
    except Fao56KcAdjustmentError as exc:
        return {
            **base,
            "status": "CLIMATE_ADJUSTMENT_INPUTS_OUTSIDE_FAO56_DOMAIN",
            "catalog_id": catalog.get("catalog_id"),
            "catalog_version": catalog.get("schema_version"),
            "crop_reference_sources": crop.get("sources", []),
            "reference_parameters": parameters,
            "reason": str(exc),
        }

    kc_end_requires_climate = parameters["kc_end"]["max"] > 0.45
    late_status = (
        "ADJUSTED"
        if late_inputs is not None and adjustment["kc_end_adjusted_range"] is not None
        else "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
        if not kc_end_requires_climate
        else "LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY"
    )
    mid_status = "ADJUSTED"
    return {
        **base,
        "status": (
            "FULLY_ADJUSTED"
            if late_status in {"ADJUSTED", "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"}
            else "PARTIALLY_ADJUSTED"
        ),
        "catalog_id": catalog.get("catalog_id"),
        "catalog_version": catalog.get("schema_version"),
        "crop_reference_sources": crop.get("sources", []),
        "reference_parameters": parameters,
        "adjustment": adjustment,
        "mid_season_status": mid_status,
        "late_season_status": late_status,
        "mid_season_climate_evidence": mid,
        "late_season_climate_evidence": late,
        "late_season_height_domain_valid": late_height_valid,
        "reason": (
            None if late_status in {"ADJUSTED", "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"}
            else "MID_SEASON_KCMID_ADJUSTED_BUT_KCEND_REQUIRES_COMPLETE_LATE_SEASON_MEAN_AND_VALID_HEIGHT"
        ),
    }
