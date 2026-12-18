"""Evidence-gated daily irrigation advisory calculations.

Implements a transparent single-Kc FAO-56 root-zone balance. The engine can
return an indicative calculation from reference/forecast inputs, but it only
releases an operational instruction when every critical input is supported by
field measurement or local validation. Raw rainfall is never accepted as
effective rainfall.
"""
from __future__ import annotations

import math
import hashlib
import hmac
import json
import os

from crop_reference_catalog import validate_crop_context
from datetime import datetime, timedelta, timezone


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



def _canonical_json(value: dict) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _evidence_subject(payload: dict, source_ids: dict) -> dict:
    source_keys = (
        "et0", "crop_coefficient", "depletion_fraction", "soil", "root_depth",
        "initial_depletion", "effective_rainfall", "field_area",
        "irrigation_system", "salinity", "drainage", "flow_rate",
    )
    normalized_sources = {key: source_ids[key] for key in source_keys if key in source_ids}
    fields = (
        "et0_mm_day", "kc", "p_at_et0_5", "field_capacity",
        "wilting_point", "effective_root_depth_m", "effective_soil_depth_m",
        "field_area_ha", "previous_depletion_mm", "effective_rainfall_mm",
        "net_irrigation_applied_mm", "application_efficiency",
        "infiltration_rate_mm_hour", "application_rate_mm_hour",
        "total_flow_rate_m3_hour", "freshness", "crop_code", "cultivar",
        "growth_stage_code", "management_scenario_id", "management_context",
    )
    return {
        "values": {key: payload.get(key, 0.0 if key == "net_irrigation_applied_mm" else None)
                   for key in fields},
        "evidence_quality": payload.get("evidence_quality") or {},
        "source_ids": normalized_sources,
    }


def create_evidence_attestation(
    payload: dict,
    issuer_id: str,
    issued_at_utc: str,
    expires_at_utc: str,
    secret: str,
) -> dict:
    """Create an admin-side HMAC attestation; never expose the secret to clients."""
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise IrrigationAdvisoryError("Evidence signing secret must contain at least 32 bytes.")
    source_ids = payload.get("source_ids") or {}
    subject = _evidence_subject(payload, source_ids)
    required_fields = [
        "et0", "kc", "p", "soil_water", "root_depth", "initial_depletion",
        "effective_rainfall", "field_area", "application_efficiency",
        "depletion_fraction",
        "infiltration_rate", "application_rate", "salinity", "drainage",
    ]
    body = {
        "issuer_id": issuer_id,
        "issued_at_utc": issued_at_utc,
        "expires_at_utc": expires_at_utc,
        "approved_fields": required_fields,
        "subject_sha256": hashlib.sha256(_canonical_json(subject)).hexdigest(),
    }
    signature = hmac.new(
        secret.encode("utf-8"), _canonical_json(body), hashlib.sha256
    ).hexdigest()
    return {**body, "signature": signature}


def _verify_evidence_attestation(
    payload: dict,
    source_ids: dict,
) -> bool:
    secret = os.getenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", "")
    approved_issuers = {
        item.strip()
        for item in os.getenv("ROOTPULSE_EVIDENCE_APPROVED_ISSUERS", "").split(",")
        if item.strip()
    }
    attestation = payload.get("evidence_attestation")
    if (len(secret.encode("utf-8")) < 32 or not approved_issuers
            or not isinstance(attestation, dict)):
        return False

    required_keys = {
        "issuer_id", "issued_at_utc", "expires_at_utc",
        "approved_fields", "subject_sha256", "signature",
    }
    if set(attestation) != required_keys:
        return False
    if (not isinstance(attestation.get("issuer_id"), str)
            or attestation["issuer_id"].strip() not in approved_issuers):
        return False

    required_fields = {
        "et0", "kc", "p", "soil_water", "root_depth", "initial_depletion",
        "effective_rainfall", "field_area", "application_efficiency",
        "depletion_fraction", "infiltration_rate", "application_rate", "salinity", "drainage",
    }
    approved = attestation.get("approved_fields")
    if not isinstance(approved, list) or not required_fields.issubset(set(approved)):
        return False

    try:
        issued = datetime.fromisoformat(attestation["issued_at_utc"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(attestation["expires_at_utc"].replace("Z", "+00:00"))
    except (TypeError, ValueError, AttributeError):
        return False
    if issued.tzinfo is None or expires.tzinfo is None:
        return False
    now = datetime.now(timezone.utc)
    if issued > now or expires <= now or expires <= issued:
        return False
    if expires - issued > timedelta(days=365):
        return False

    subject = _evidence_subject(payload, source_ids)
    expected_subject = hashlib.sha256(_canonical_json(subject)).hexdigest()
    if not hmac.compare_digest(
        str(attestation.get("subject_sha256", "")), expected_subject
    ):
        return False

    body = {key: value for key, value in attestation.items() if key != "signature"}
    expected_signature = hmac.new(
        secret.encode("utf-8"), _canonical_json(body), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(
        str(attestation.get("signature", "")), expected_signature
    )


def next_previous_depletion_mm(
    end_of_day_depletion_before_irrigation_mm: float,
    actual_net_irrigation_applied_after_recommendation_mm: float,
    total_available_water_mm: float,
) -> float:
    """Advance the root-zone state using irrigation actually applied.

    The daily result reports depletion before the recommended refill. Only
    the net water actually applied after that result may be subtracted before
    persisting the next day's previous_depletion_mm.
    """
    depletion = _number(
        end_of_day_depletion_before_irrigation_mm,
        "end_of_day_depletion_before_irrigation_mm",
        0.0,
        1000.0,
    )
    applied = _number(
        actual_net_irrigation_applied_after_recommendation_mm,
        "actual_net_irrigation_applied_after_recommendation_mm",
        0.0,
        1000.0,
    )
    taw = _number(total_available_water_mm, "total_available_water_mm", 0.0, 2000.0)
    return min(taw, max(0.0, depletion - applied))


def calculate_daily_irrigation_advisory(payload: dict) -> dict:
    """Calculate one daily root-zone step and gate operational instructions.

    Depths are mm, root/soil depths are m, area is ha, and flow is m3/hour.
    effective_rainfall_mm must already be a measured or locally validated
    effective amount; raw precipitation is rejected by the evidence enum.
    """
    if not isinstance(payload, dict):
        raise IrrigationAdvisoryError("Payload must be an object.")

    try:
        crop_reference = validate_crop_context(
            payload.get("crop_code", ""),
            payload.get("growth_stage_code", ""),
            payload.get("management_scenario_id", ""),
            payload.get("management_context") or {},
        )
    except ValueError as exc:
        raise IrrigationAdvisoryError(str(exc)) from exc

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
    available_for_et = max(
        0.0,
        taw - previous_depletion + effective_rain + net_irrigation_applied,
    )
    etc_actual = min(ks * etc_potential, available_for_et)
    crop_water_stress_deficit = max(0.0, etc_potential - etc_actual)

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
        "et0": {"LOCALLY_VALIDATED"},
        "kc": {"LOCALLY_VALIDATED"},
        "p": {"FAO_REFERENCE_REVIEWED", "LOCALLY_VALIDATED"},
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
        "et0", "crop_coefficient", "depletion_fraction", "soil", "root_depth",
        "initial_depletion", "effective_rainfall", "field_area",
        "irrigation_system", "salinity", "drainage",
    ]
    normalized_sources = {
        key: _required_source(source_ids, key) for key in required_sources
    }
    if "flow_rate" in source_ids:
        normalized_sources["flow_rate"] = _required_source(source_ids, "flow_rate")
    attestation_verified = _verify_evidence_attestation(payload, normalized_sources)
    if not attestation_verified:
        reasons.append("trusted_server_side_evidence_attestation_missing_or_invalid")

    flow = payload.get("total_flow_rate_m3_hour")
    flow_quality = quality.get("flow_rate")
    runtime_available = False
    runtime_hours = None
    if flow is not None:
        flow = _number(flow, "total_flow_rate_m3_hour", 0.01, 1000000.0)
        if (flow_quality in {"FIELD_MEASURED", "LOCALLY_VALIDATED"}
                and normalized_sources.get("flow_rate")):
            runtime_available = True
            runtime_hours = gross_volume / flow

    operational = not reasons
    status_labels_ar = {
        "IRRIGATION_REQUIRED": "الري مطلوب",
        "NO_IRRIGATION_REQUIRED": "لا يلزم بدء الري اليوم",
        "BLOCKED_BY_EVIDENCE": "تعليمات الري محجوبة لعدم كفاية الأدلة",
    }
    reason_labels_ar = {
        "et0_evidence_not_operationally_valid": "البخر-نتح المرجعي ET0 لم يجتز التحقق المحلي.",
        "kc_evidence_not_operationally_valid": "معامل المحصول Kc غير معتمد محليًا لهذه المرحلة.",
        "p_evidence_not_operationally_valid": "معامل استنزاف الماء p أو مصدره غير موثق.",
        "soil_water_evidence_not_operationally_valid": "قيم السعة الحقلية ونقطة الذبول ليست من تحليل أو قياس موثق.",
        "root_depth_evidence_not_operationally_valid": "عمق الجذور الفعال غير موثق ميدانيًا.",
        "initial_depletion_evidence_not_operationally_valid": "حالة استنزاف الماء السابقة غير مقاسة أو غير متتبعة باستمرار.",
        "effective_rainfall_evidence_not_operationally_valid": "المطر الفعّال غير مقاس أو غير متحقق محليًا.",
        "field_area_evidence_not_operationally_valid": "مساحة القطعة غير ممسوحة أو غير متحققة جيوديسيًا.",
        "application_efficiency_evidence_not_operationally_valid": "كفاءة تطبيق نظام الري غير مقاسة أو غير معتمدة.",
        "infiltration_rate_evidence_not_operationally_valid": "معدل تسرب التربة غير مقاس أو غير معتمد.",
        "application_rate_evidence_not_operationally_valid": "معدل تطبيق مياه الري غير مقاس أو غير معتمد.",
        "salinity_evidence_not_operationally_valid": "حالة ملوحة التربة ومياه الري غير مقيمة.",
        "drainage_evidence_not_operationally_valid": "حالة الصرف غير مقيمة.",
        "weather_or_input_freshness_not_fresh": "بعض بيانات الطقس أو المدخلات قديمة.",
        "application_rate_exceeds_measured_infiltration_rate": "معدل تطبيق الري أعلى من معدل تسرب التربة المقاس.",
        "trusted_server_side_evidence_attestation_missing_or_invalid": "اعتماد المختص الموثق أو توقيعه الرقمي مفقود أو غير صالح.",
    }
    blocking_reasons_ar = [
        reason_labels_ar.get(reason, "تعذر التحقق من أحد مدخلات التقييم.")
        for reason in reasons
    ]

    if operational and irrigation_triggered:
        status = "IRRIGATION_REQUIRED"
        if runtime_available and runtime_hours is not None:
            duration_minutes = runtime_hours * 60.0
            instruction = (
                f"حان موعد الري وفق ميزان الماء اليومي. طبّق عمقًا إجماليًا قدره "
                f"{gross_depth:.1f} mm، بما يعادل {gross_volume:.1f} m³ "
                f"على مساحة {area:.3f} ha. زمن التشغيل التقديري وفق التدفق المقاس: "
                f"{runtime_hours:.2f} ساعة ({duration_minutes:.0f} دقيقة). "
                "راقب انتظام التوزيع أثناء التشغيل."
            )
        else:
            instruction = (
                f"حان موعد الري وفق ميزان الماء اليومي. كمية التطبيق الإجمالية "
                f"{gross_depth:.1f} mm، بما يعادل {gross_volume:.1f} m³ "
                f"على مساحة {area:.3f} ha. لا يمكن تحديد زمن تشغيل المضخة "
                "دون وجود تصريف كلي مقاس وموثق."
            )
    elif operational:
        status = "NO_IRRIGATION_REQUIRED"
        instruction = (
            "لا يبدأ الري اليوم وفق ميزان الماء المتاح في منطقة الجذور. "
            "استمر في تسجيل الطقس والمطر والري ورطوبة التربة وأعد التقييم في اليوم التالي."
        )
    else:
        status = "BLOCKED_BY_EVIDENCE"
        instruction = None

    return {
        "model": "ROOTPULSE_FAO56_DAILY_SINGLE_KC_V1",
        "reference_method": FAO56_REV1_2025,
        "crop_reference_context": crop_reference,
        "operational_recommendation_allowed": operational,
        "quantitative_irrigation_outputs_released": operational,
        "recommendation_status": status,
        "recommendation_status_ar": status_labels_ar[status],
        "instruction": instruction,
        "blocking_reasons": reasons,
        "blocking_reasons_ar": blocking_reasons_ar,
        "blocking_message_ar": None if operational else "لا تعتمد أي كمية أو مدة ري قبل استكمال الأدلة التالية: " + " ".join(blocking_reasons_ar),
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
            "crop_water_stress_deficit_mm_day": crop_water_stress_deficit,
        },
        "root_zone": {
            "total_available_water_mm": taw,
            "adjusted_depletion_fraction_p": p_adjusted,
            "readily_available_water_mm": raw,
            "previous_depletion_mm": previous_depletion,
            # This is the pre-recommended-irrigation state. Advance it
            # using the net irrigation actually applied before tomorrow.
            "end_of_day_depletion_mm": depletion,
            "end_of_day_depletion_before_recommended_irrigation_mm": depletion,
            "recommended_refill_mm": net_refill if operational else None,
            "next_day_state_note": (
                "Use next_previous_depletion_mm() with the actual applied net irrigation."
            ),
            "water_above_field_capacity_mm": excess_water,
            "unmet_root_zone_demand_mm": water_above_root_zone_capacity,
            "irrigation_triggered": irrigation_triggered if operational else None,
        },
        "irrigation": {
            "net_refill_depth_mm": net_refill if operational else None,
            "gross_application_depth_mm": gross_depth if operational else None,
            "net_volume_m3": net_volume if operational else None,
            "gross_volume_m3": gross_volume if operational else None,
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
            "trusted_attestation_verified": attestation_verified,
        },
        "limitations": [
            "Single-Kc daily approximation; it does not separate soil evaporation from crop transpiration.",
            "Effective rainfall must be measured or locally validated; raw rainfall is not accepted.",
            "No salinity leaching requirement is calculated.",
            "No capillary rise, runoff routing, or detailed deep-percolation model is included.",
            "Operational release requires all evidence gates and local agronomic approval.",
        ],
    }
