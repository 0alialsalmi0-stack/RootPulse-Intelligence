"""Farm-scoped evidence context assessment for RootPulse.

This module aligns already-normalized source observations to one farm and
assessment date. It does not average providers, infer root-zone moisture from
spectral indices, or independently authorize an irrigation instruction.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


EVIDENCE_CLASSES = {
    "MEASURED",
    "LOCALLY_VALIDATED",
    "MODEL_ESTIMATE",
    "FORECAST",
    "REMOTE_SENSING_ESTIMATE",
    "REFERENCE_PRIOR",
    "HISTORICAL_REFERENCE",
    "FARMER_REPORTED",
}
OPERATION_TYPES = {"IRRIGATION", "OBSERVED_RAINFALL", "FIELD_OBSERVATION"}


class FarmEvidenceAssessmentError(ValueError):
    """Raised when a farm evidence bundle is malformed or ambiguous."""


def _text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FarmEvidenceAssessmentError(f"{label} must be a non-empty string.")
    return value.strip()


def _number(value, label: str, minimum: float | None = None,
            maximum: float | None = None) -> float:
    if isinstance(value, bool):
        raise FarmEvidenceAssessmentError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise FarmEvidenceAssessmentError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise FarmEvidenceAssessmentError(f"{label} must be finite.")
    if minimum is not None and result < minimum:
        raise FarmEvidenceAssessmentError(f"{label} must be at least {minimum}.")
    if maximum is not None and result > maximum:
        raise FarmEvidenceAssessmentError(f"{label} must be at most {maximum}.")
    return result


def _iso_date(value, label: str) -> date:
    try:
        parsed = date.fromisoformat(_text(value, label))
    except ValueError as exc:
        raise FarmEvidenceAssessmentError(f"{label} must use YYYY-MM-DD.") from exc
    return parsed


def _iso_datetime(value, label: str) -> datetime:
    raw = _text(value, label)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FarmEvidenceAssessmentError(f"{label} must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FarmEvidenceAssessmentError(f"{label} must include a timezone offset.")
    return parsed.astimezone(timezone.utc)


def _source(source: dict, label: str) -> tuple[str, str]:
    if not isinstance(source, dict):
        raise FarmEvidenceAssessmentError(f"{label} must be an object.")
    source_id = _text(source.get("source_id"), f"{label}.source_id")
    evidence_class = _text(source.get("evidence_class"), f"{label}.evidence_class")
    if evidence_class not in EVIDENCE_CLASSES:
        raise FarmEvidenceAssessmentError(
            f"{label}.evidence_class is not a supported evidence class."
        )
    return source_id, evidence_class


def _assess_weather(weather: dict | None, assessment_date: date) -> dict:
    if weather is None:
        return {"available": False, "role": "WEATHER_CONTEXT",
                "reason": "WEATHER_EVIDENCE_MISSING"}
    source_id, evidence_class = _source(weather, "weather")
    valid_date = _iso_date(weather.get("valid_date"), "weather.valid_date")
    et0 = _number(weather.get("et0_mm_day"), "weather.et0_mm_day", 0, 25)
    return {
        "available": valid_date == assessment_date,
        "role": "REFERENCE_EVAPOTRANSPIRATION",
        "source_id": source_id,
        "evidence_class": evidence_class,
        "valid_date": valid_date.isoformat(),
        "et0_mm_day": et0,
        "reason": None if valid_date == assessment_date else "WEATHER_DATE_MISMATCH",
        "limitations": [
            "ET0 is atmospheric reference demand, not crop ET or soil moisture.",
            "Forecast ET0 remains forecast evidence and is not a field measurement.",
        ],
    }


def _assess_water_balance(balance: dict | None, assessment_date: date,
                          operations: list[dict], farm_timezone: ZoneInfo) -> dict:
    if balance is None:
        return {"available": False, "role": "ROOT_ZONE_WATER_BALANCE",
                "status": "UNAVAILABLE", "reason": "ROOT_ZONE_STATE_MISSING"}
    state_date = _iso_date(balance.get("state_date"), "water_balance.state_date")
    continuity = _text(balance.get("continuity_status"),
                       "water_balance.continuity_status")
    depletion = _number(balance.get("depletion_mm"),
                        "water_balance.depletion_mm", 0)
    taw = _number(balance.get("total_available_water_mm"),
                  "water_balance.total_available_water_mm", 0.000001)
    raw = _number(balance.get("readily_available_water_mm"),
                  "water_balance.readily_available_water_mm", 0)
    if raw > taw or depletion > taw:
        raise FarmEvidenceAssessmentError(
            "Water-balance depletion and RAW cannot exceed TAW."
        )

    later_operations = []
    latest_irrigation = None
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise FarmEvidenceAssessmentError(f"operations[{index}] must be an object.")
        operation_type = _text(operation.get("type"), f"operations[{index}].type")
        if operation_type not in OPERATION_TYPES:
            raise FarmEvidenceAssessmentError(
                f"operations[{index}].type is unsupported."
            )
        occurred = _iso_datetime(operation.get("occurred_at"),
                                  f"operations[{index}].occurred_at")
        if occurred.astimezone(farm_timezone).date() > state_date:
            later_operations.append({
                "type": operation_type,
                "occurred_at": occurred.isoformat(),
            })
        if operation_type == "IRRIGATION" and (
            latest_irrigation is None or occurred > latest_irrigation
        ):
            latest_irrigation = occurred

    if state_date > assessment_date:
        status, reason = "UNAVAILABLE", "WATER_BALANCE_FROM_FUTURE"
    elif continuity != "CONTINUOUS":
        status, reason = "UNAVAILABLE", "WATER_BALANCE_NOT_CONTINUOUS"
    elif later_operations:
        status, reason = "REPLAY_REQUIRED", "FARM_OPERATIONS_AFTER_BALANCE_STATE"
    elif state_date != assessment_date:
        status, reason = "UNAVAILABLE", "WATER_BALANCE_DATE_MISMATCH"
    else:
        status = (
            "AT_OR_ABOVE_READILY_AVAILABLE_WATER_TRIGGER"
            if depletion >= raw else "BELOW_READILY_AVAILABLE_WATER_TRIGGER"
        )
        reason = None

    return {
        "available": status in {
            "AT_OR_ABOVE_READILY_AVAILABLE_WATER_TRIGGER",
            "BELOW_READILY_AVAILABLE_WATER_TRIGGER",
        },
        "role": "ROOT_ZONE_WATER_BALANCE",
        "status": status,
        "reason": reason,
        "state_date": state_date.isoformat(),
        "continuity_status": continuity,
        "depletion_mm": depletion,
        "total_available_water_mm": taw,
        "readily_available_water_mm": raw,
        "depletion_fraction_of_taw": round(depletion / taw, 6),
        "latest_irrigation_at_utc": (
            latest_irrigation.isoformat() if latest_irrigation else None
        ),
        "operations_requiring_replay": later_operations,
        "limitations": [
            "A logged irrigation event must be incorporated into the daily balance before it can affect the next assessment.",
            "The trigger is a modelled root-zone depletion threshold, not a direct sensor reading.",
        ],
    }


def _assess_sentinel(satellite: dict | None) -> dict:
    if satellite is None:
        return {"available": False, "role": "VEGETATION_AND_SURFACE_SPECTRAL_INDICATORS",
                "reason": "SENTINEL_EVIDENCE_MISSING"}
    source_id = _text(satellite.get("source_id"), "sentinel.source_id")
    acquired = _iso_datetime(satellite.get("acquired_at"), "sentinel.acquired_at")
    status = _text(satellite.get("status"), "sentinel.status")
    valid_fraction = _number(satellite.get("valid_pixel_fraction"),
                             "sentinel.valid_pixel_fraction", 0, 1)
    valid_count = int(_number(satellite.get("valid_pixel_count"),
                              "sentinel.valid_pixel_count", 0))
    usable = status == "USABLE_SURFACE_INDICATORS" and valid_count > 0 and valid_fraction > 0
    ndvi = satellite.get("ndvi_median")
    ndmi = satellite.get("ndmi_median")
    if ndvi is not None:
        ndvi = _number(ndvi, "sentinel.ndvi_median", -1, 1)
    if ndmi is not None:
        ndmi = _number(ndmi, "sentinel.ndmi_median", -1, 1)
    return {
        "available": usable,
        "role": "VEGETATION_AND_SURFACE_SPECTRAL_INDICATORS",
        "source_id": source_id,
        "acquired_at_utc": acquired.isoformat(),
        "status": status,
        "valid_pixel_count": valid_count,
        "valid_pixel_fraction": valid_fraction,
        "ndvi_median": ndvi,
        "ndmi_median": ndmi,
        "reason": None if usable else "SENTINEL_SPATIAL_OR_PIXEL_QUALITY_INSUFFICIENT",
        "limitations": [
            "NDVI and NDMI are spectral vegetation/canopy indicators, not direct soil-water measurements.",
            "A single scene cannot establish a trend; compare only with seasonally and spatially compatible baselines.",
            "Cloud masking and valid-pixel fraction must be inspected for the actual farm polygon.",
        ],
    }


def _assess_wapor(wapor: dict | None) -> dict:
    if wapor is None:
        return {"available": False, "role": "REMOTE_SENSING_RELATIVE_MOISTURE",
                "reason": "WAPOR_EVIDENCE_MISSING"}
    source_id = _text(wapor.get("source_id"), "wapor.source_id")
    period_end = _iso_date(wapor.get("period_end"), "wapor.period_end")
    quality = _text(wapor.get("quality_status"), "wapor.quality_status")
    pixel_count = int(_number(wapor.get("valid_pixel_count"),
                              "wapor.valid_pixel_count", 0))
    valid_fraction = _number(wapor.get("valid_pixel_fraction"),
                             "wapor.valid_pixel_fraction", 0, 1)
    relative = _number(wapor.get("relative_moisture_percent"),
                       "wapor.relative_moisture_percent", 0, 100)
    spatial_resolution = _number(wapor.get("spatial_resolution_m"),
                                  "wapor.spatial_resolution_m", 0.001)
    usable = (
        quality == "SPATIAL_SUPPORT_AVAILABLE"
        and pixel_count >= 3
        and valid_fraction > 0
        and wapor.get("not_direct_root_zone_measurement") is True
    )
    return {
        "available": usable,
        "role": "REMOTE_SENSING_RELATIVE_MOISTURE",
        "source_id": source_id,
        "period_end": period_end.isoformat(),
        "quality_status": quality,
        "relative_moisture_percent": relative,
        "valid_pixel_count": pixel_count,
        "valid_pixel_fraction": valid_fraction,
        "spatial_resolution_m": spatial_resolution,
        "reason": None if usable else "WAPOR_SPATIAL_SUPPORT_OR_METADATA_INSUFFICIENT",
        "limitations": [
            "WaPOR relative soil-moisture products are remote-sensing/model estimates, not direct root-zone volumetric water content.",
            "A coarse pixel may mix the farm with surrounding land; inadequate support must not drive a farm-level instruction.",
            "Relative moisture must not be converted to field capacity, wilting point, or root-zone depletion without a validated model.",
        ],
    }


def _assess_calendar(calendar: dict | None, crop_code: str) -> dict:
    if calendar is None:
        return {"available": False, "role": "SEASONAL_CROP_CONTEXT",
                "reason": "CROP_CALENDAR_MISSING"}
    source_id = _text(calendar.get("source_id"), "calendar.source_id")
    calendar_crop = _text(calendar.get("crop_code"), "calendar.crop_code").upper()
    if calendar_crop != crop_code:
        return {"available": False, "role": "SEASONAL_CROP_CONTEXT",
                "source_id": source_id, "reason": "CALENDAR_CROP_MISMATCH"}
    precision = _text(calendar.get("date_precision"), "calendar.date_precision")
    evidence_class = _text(calendar.get("evidence_class"),
                           "calendar.evidence_class")
    if evidence_class not in EVIDENCE_CLASSES:
        raise FarmEvidenceAssessmentError("calendar.evidence_class is unsupported.")
    return {
        "available": True,
        "role": "SEASONAL_CROP_CONTEXT",
        "source_id": source_id,
        "crop_code": calendar_crop,
        "zone_id": _text(calendar.get("zone_id"), "calendar.zone_id"),
        "growth_stage_code": _text(calendar.get("growth_stage_code"),
                                   "calendar.growth_stage_code"),
        "date_precision": precision,
        "evidence_class": evidence_class,
        "operational_use_allowed": False,
        "limitations": [
            "A seasonal reference calendar provides context; it does not override the farmer's actual planting date or observed crop stage.",
            "Monthly or half-month calendar windows are not daily irrigation instructions.",
        ],
    }


def assess_farm_evidence(payload: dict) -> dict:
    """Assess a normalized, farm-scoped bundle without issuing irrigation orders."""
    if not isinstance(payload, dict):
        raise FarmEvidenceAssessmentError("Payload must be an object.")
    farm = payload.get("farm")
    if not isinstance(farm, dict):
        raise FarmEvidenceAssessmentError("farm must be an object.")
    farm_id = _text(farm.get("farm_id"), "farm.farm_id")
    crop_code = _text(farm.get("crop_code"), "farm.crop_code").upper()
    assessment_date = _iso_date(payload.get("assessment_date"), "assessment_date")
    timezone_name = _text(farm.get("timezone"), "farm.timezone")
    try:
        farm_timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise FarmEvidenceAssessmentError("farm.timezone must be a valid IANA timezone.") from exc
    operations = payload.get("operations", [])
    if not isinstance(operations, list):
        raise FarmEvidenceAssessmentError("operations must be a list.")

    weather = _assess_weather(payload.get("weather"), assessment_date)
    balance = _assess_water_balance(
        payload.get("water_balance"), assessment_date, operations, farm_timezone
    )
    sentinel = _assess_sentinel(payload.get("sentinel2"))
    wapor = _assess_wapor(payload.get("wapor"))
    calendar = _assess_calendar(payload.get("calendar"), crop_code)

    available = [
        item for item in (weather, balance, sentinel, wapor, calendar)
        if item.get("available")
    ]
    if balance["status"] == "REPLAY_REQUIRED":
        overall = "BALANCE_REPLAY_REQUIRED"
    elif balance["status"] == "AT_OR_ABOVE_READILY_AVAILABLE_WATER_TRIGGER":
        overall = "ROOT_ZONE_BALANCE_AT_TRIGGER"
    elif balance["status"] == "BELOW_READILY_AVAILABLE_WATER_TRIGGER":
        overall = "ROOT_ZONE_BALANCE_BELOW_TRIGGER"
    else:
        overall = "INSUFFICIENT_ROOT_ZONE_STATE"

    return {
        "assessment_schema": "ROOTPULSE_FARM_EVIDENCE_CONTEXT_V1",
        "farm_id": farm_id,
        "crop_code": crop_code,
        "assessment_date": assessment_date.isoformat(),
        "assessment_status": overall,
        "available_evidence_count": len(available),
        "evidence": {
            "weather": weather,
            "root_zone_water_balance": balance,
            "sentinel2": sentinel,
            "wapor": wapor,
            "crop_calendar": calendar,
        },
        "cross_source_policy": {
            "provider_values_averaged": False,
            "satellite_indices_used_as_root_zone_moisture": False,
            "calendar_used_as_irrigation_instruction": False,
            "operational_irrigation_instruction_allowed": False,
            "reason": "This endpoint assesses context only; quantitative irrigation release remains subject to the separate agronomic evidence gate.",
        },
    }
