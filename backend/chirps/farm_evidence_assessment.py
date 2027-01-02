"""Farm-scoped evidence context assessment for RootPulse.

This module aligns already-normalized source observations to one farm and
assessment date. It does not average providers, infer root-zone moisture from
spectral indices, or independently authorize an irrigation instruction.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from crop_soil_capacity import (
    CropSoilCapacityError,
    build_crop_soil_capacity_reference,
)

from crop_phenology import (
    CropPhenologyError,
    resolve_crop_phenology,
)

from stage_climate_aggregator import (
    StageClimateAggregationError,
    aggregate_stage_climate,
)

from crop_kc_climate_assessment import (
    CropKcClimateAssessmentError,
    assess_climate_adjusted_crop_coefficients,
)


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


def _assess_historical_weather(
    historical_weather: dict | None,
    assessment_date: date,
    farm_timezone_name: str,
    farm_latitude: float | None,
    farm_longitude: float | None,
) -> dict:
    if historical_weather is None:
        return {
            "available": False,
            "role": "HISTORICAL_DAILY_WEATHER_REANALYSIS",
            "status": "UNAVAILABLE",
            "reason": "HISTORICAL_WEATHER_EVIDENCE_MISSING",
        }

    source_id, evidence_class = _source(historical_weather, "historical_weather")
    if source_id != "open_meteo_era5_seamless_reanalysis":
        raise FarmEvidenceAssessmentError("Unexpected historical weather source.")
    if evidence_class != "MODEL_ESTIMATE":
        raise FarmEvidenceAssessmentError(
            "Historical ERA5-Seamless evidence must remain MODEL_ESTIMATE."
        )
    if historical_weather.get("data_kind") != "REANALYSIS_NOT_FIELD_OBSERVATION":
        raise FarmEvidenceAssessmentError("Historical weather data kind is invalid.")
    if historical_weather.get("raw_precipitation_is_effective_rainfall") is not False:
        raise FarmEvidenceAssessmentError(
            "Raw historical precipitation cannot be relabelled effective rainfall."
        )
    if historical_weather.get("operational_recommendation_allowed") is not False:
        raise FarmEvidenceAssessmentError(
            "Historical reanalysis cannot authorize operational recommendations."
        )

    start_date = _iso_date(
        historical_weather.get("start_date"), "historical_weather.start_date"
    )
    end_date = _iso_date(
        historical_weather.get("end_date"), "historical_weather.end_date"
    )
    interval_days = (end_date - start_date).days + 1
    if start_date > end_date or not 1 <= interval_days <= 366:
        raise FarmEvidenceAssessmentError(
            "Historical weather date window must contain 1 to 366 ordered days."
        )
    if end_date > assessment_date:
        raise FarmEvidenceAssessmentError(
            "Historical weather cannot include dates after assessment_date."
        )
    if historical_weather.get("recency_status") != "PAST_EXPECTED_PUBLICATION_DELAY":
        raise FarmEvidenceAssessmentError(
            "Historical weather is not confirmed beyond the provider publication delay."
        )

    timezone_name = _text(historical_weather.get("timezone"), "historical_weather.timezone")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise FarmEvidenceAssessmentError(
            "historical_weather.timezone must be a valid IANA timezone."
        ) from exc
    timezone_match = timezone_name == farm_timezone_name

    requested_latitude = _number(
        historical_weather.get("requested_latitude"),
        "historical_weather.requested_latitude",
        -90,
        90,
    )
    requested_longitude = _number(
        historical_weather.get("requested_longitude"),
        "historical_weather.requested_longitude",
        -180,
        180,
    )
    if farm_latitude is None or farm_longitude is None:
        raise FarmEvidenceAssessmentError(
            "Farm coordinates are required to assess historical weather provenance."
        )
    coordinates_match = (
        abs(requested_latitude - farm_latitude) <= 1e-6
        and abs(requested_longitude - farm_longitude) <= 1e-6
    )
    if not coordinates_match:
        raise FarmEvidenceAssessmentError(
            "Historical weather coordinates do not match the assessed farm."
        )

    units = historical_weather.get("units")
    if not isinstance(units, dict) or (
        units.get("precipitation_sum") != "mm/day"
        or units.get("et0_fao_evapotranspiration") != "mm/day"
    ):
        raise FarmEvidenceAssessmentError(
            "Historical precipitation and ET0 must both use mm/day."
        )

    climate_units_available = (
        units.get("relative_humidity_2m_min") == "%"
        and units.get("wind_speed_10m_mean") == "m/s"
    )
    if (
        "relative_humidity_2m_min" in units
        and units.get("relative_humidity_2m_min") != "%"
    ) or (
        "wind_speed_10m_mean" in units
        and units.get("wind_speed_10m_mean") != "m/s"
    ):
        raise FarmEvidenceAssessmentError(
            "Historical RHmin must use percent and mean 10 m wind must use m/s."
        )

    records = historical_weather.get("records")
    if not isinstance(records, list) or len(records) != interval_days:
        raise FarmEvidenceAssessmentError(
            "Historical weather must preserve one record per requested calendar day."
        )
    daily_records = []
    usable_count = 0
    complete_count = 0
    expected_date = start_date
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise FarmEvidenceAssessmentError(
                f"historical_weather.records[{index}] must be an object."
            )
        record_date = _iso_date(
            record.get("date"), f"historical_weather.records[{index}].date"
        )
        if record_date != expected_date:
            raise FarmEvidenceAssessmentError(
                "Historical weather dates must be unique, ordered and contiguous."
            )
        expected_date += timedelta(days=1)
        record_status = _text(
            record.get("record_status"),
            f"historical_weather.records[{index}].record_status",
        )
        if record_status not in {"COMPLETE", "PARTIAL", "MISSING_DATE"}:
            raise FarmEvidenceAssessmentError(
                f"historical_weather.records[{index}].record_status is unsupported."
            )
        precipitation = record.get("precipitation_sum")
        et0 = record.get("et0_fao_evapotranspiration")
        relative_humidity_min = record.get("relative_humidity_2m_min")
        wind_speed_10m_mean = record.get("wind_speed_10m_mean")
        precipitation_value = (
            None if precipitation is None else _number(
                precipitation,
                f"historical_weather.records[{index}].precipitation_sum",
                0,
                1000,
            )
        )
        et0_value = (
            None if et0 is None else _number(
                et0,
                f"historical_weather.records[{index}].et0_fao_evapotranspiration",
                0,
                25,
            )
        )
        if record_status == "MISSING_DATE" and (
            precipitation_value is not None or et0_value is not None
        ):
            raise FarmEvidenceAssessmentError(
                "MISSING_DATE records cannot carry precipitation or ET0 values."
            )
        relative_humidity_min_value = (
            None if relative_humidity_min is None or not climate_units_available
            else _number(
                relative_humidity_min,
                f"historical_weather.records[{index}].relative_humidity_2m_min",
                0,
                100,
            )
        )
        wind_speed_10m_mean_value = (
            None if wind_speed_10m_mean is None or not climate_units_available
            else _number(
                wind_speed_10m_mean,
                f"historical_weather.records[{index}].wind_speed_10m_mean",
                0,
                100,
            )
        )
        if record_status == "MISSING_DATE" and (
            relative_humidity_min_value is not None
            or wind_speed_10m_mean_value is not None
        ):
            raise FarmEvidenceAssessmentError(
                "MISSING_DATE records cannot carry climate adjustment inputs."
            )
        if record_status == "COMPLETE":
            complete_count += 1
            if precipitation_value is None or et0_value is None:
                raise FarmEvidenceAssessmentError(
                    "COMPLETE records must include precipitation and ET0."
                )
        day_usable = precipitation_value is not None and et0_value is not None
        if day_usable and timezone_match:
            usable_count += 1
        daily_records.append({
            "date": record_date.isoformat(),
            "record_status": record_status,
            "raw_precipitation_mm_day": precipitation_value,
            "et0_reference_mm_day": et0_value,
            "usable_for_daily_water_balance": bool(day_usable and timezone_match),
            "relative_humidity_2m_min_percent": relative_humidity_min_value,
            "wind_speed_10m_mean_m_s": wind_speed_10m_mean_value,
            "climate_adjustment_inputs_available": (
                relative_humidity_min_value is not None
                and wind_speed_10m_mean_value is not None
                and timezone_match
            ),
            "raw_precipitation_is_effective_rainfall": False,
        })

    if not timezone_match:
        status = "QUALITY_CONFLICTED"
        reason = "FARM_AND_HISTORICAL_PROVIDER_TIMEZONES_DIFFER"
    elif usable_count == interval_days and complete_count == interval_days:
        status = "AVAILABLE"
        reason = None
    elif usable_count > 0:
        status = "PARTIAL"
        reason = "SOME_DAILY_RECORDS_ARE_PARTIAL_OR_MISSING"
    else:
        status = "NO_VALID_DAILY_WATER_BALANCE_RECORDS"
        reason = "NO_DAYS_WITH_BOTH_RAW_PRECIPITATION_AND_ET0"

    return {
        "available": usable_count > 0 and timezone_match,
        "role": "HISTORICAL_DAILY_WEATHER_REANALYSIS",
        "status": status,
        "reason": reason,
        "source_id": source_id,
        "evidence_class": evidence_class,
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "date_window": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "day_count": interval_days,
        },
        "timezone": timezone_name,
        "timezone_match": timezone_match,
        "coordinates_match": coordinates_match,
        "daily_record_count": interval_days,
        "daily_complete_record_count": complete_count,
        "daily_water_balance_usable_record_count": usable_count,
        "daily_records": daily_records,
        "raw_precipitation_is_effective_rainfall": False,
        "et0_fao56_recalculation_is_independent_validation": False,
        "api_usage_mode": historical_weather.get("api_usage_mode"),
        "attribution": historical_weather.get("attribution"),
        "data_license": historical_weather.get("data_license"),
        "publication_delay_days": historical_weather.get("publication_delay_days"),
        "provider_billing_call_equivalent_estimate": historical_weather.get(
            "provider_billing_call_equivalent_estimate"
        ),
        "grid_cell": {
            "latitude": historical_weather.get("grid_cell_latitude"),
            "longitude": historical_weather.get("grid_cell_longitude"),
            "elevation_m": historical_weather.get("grid_elevation_m"),
            "spatial_resolution_note": historical_weather.get("spatial_resolution_note"),
        },
        "et0_cross_check_semantics": historical_weather.get(
            "et0_cross_check_semantics"
        ),
        "operational_use_allowed": False,
        "limitations": [
            "ERA5-Seamless is gridded reanalysis, not an in-field weather-station observation.",
            "Raw precipitation is not effective rainfall or infiltrated water.",
            "ET0 is atmospheric reference demand, not crop ET or root-zone moisture.",
            "The FAO-56 recalculation from daily aggregated reanalysis inputs is diagnostic, not independent validation.",
            "This daily series does not initialize or update root-zone depletion without a continuous soil-water balance and operation history.",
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


def _assess_sentinel(
    satellite: dict | None,
    assessment_date: date,
    farm_timezone: ZoneInfo,
) -> dict:
    if satellite is None:
        return {"available": False, "role": "VEGETATION_AND_SURFACE_SPECTRAL_INDICATORS",
                "reason": "SENTINEL_EVIDENCE_MISSING"}
    source_id = _text(satellite.get("source_id"), "sentinel.source_id")
    acquired = _iso_datetime(satellite.get("acquired_at"), "sentinel.acquired_at")
    if acquired.astimezone(farm_timezone).date() > assessment_date:
        raise FarmEvidenceAssessmentError(
            "Sentinel-2 acquisition date cannot be after assessment_date in the farm timezone."
        )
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


def _assess_wapor(wapor: dict | None, assessment_date: date) -> dict:
    if wapor is None:
        return {"available": False, "role": "REMOTE_SENSING_RELATIVE_MOISTURE",
                "reason": "WAPOR_EVIDENCE_MISSING"}
    source_id = _text(wapor.get("source_id"), "wapor.source_id")
    period_end = _iso_date(wapor.get("period_end"), "wapor.period_end")
    if period_end > assessment_date:
        raise FarmEvidenceAssessmentError(
            "WaPOR period_end cannot be after assessment_date."
        )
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


def _assess_wapor_aeti(aeti: dict | None, assessment_date: date) -> dict:
    if aeti is None:
        return {"available": False, "role": "ACTUAL_ET_AND_INTERCEPTION_CONTEXT", "reason": "WAPOR_AETI_EVIDENCE_MISSING"}
    source_id, evidence_class = _source(aeti, "wapor_aeti")
    if evidence_class != "REMOTE_SENSING_ESTIMATE":
        raise FarmEvidenceAssessmentError("WaPOR AETI must remain a remote-sensing estimate.")
    start = _iso_date(aeti.get("period_start"), "wapor_aeti.period_start")
    end = _iso_date(aeti.get("period_end"), "wapor_aeti.period_end")
    if start > end or end > assessment_date or aeti.get("unit") != "mm/day":
        raise FarmEvidenceAssessmentError("WaPOR AETI period or unit is invalid.")
    mean = _number(aeti.get("mean_mm_day"), "wapor_aeti.mean_mm_day", 0)
    median_value = _number(aeti.get("median_mm_day"), "wapor_aeti.median_mm_day", 0)
    days = int(_number(aeti.get("period_days"), "wapor_aeti.period_days", 1, 31))
    depth = _number(aeti.get("period_depth_mm"), "wapor_aeti.period_depth_mm", 0)
    if days != (end - start).days + 1 or not math.isclose(depth, mean * days, rel_tol=1e-6, abs_tol=1e-6):
        raise FarmEvidenceAssessmentError("WaPOR AETI period depth is inconsistent.")
    pixels = int(_number(aeti.get("valid_pixel_count"), "wapor_aeti.valid_pixel_count", 0))
    fraction = _number(aeti.get("valid_pixel_fraction"), "wapor_aeti.valid_pixel_fraction", 0, 1)
    coverage = _number(aeti.get("geometry_coverage_fraction"), "wapor_aeti.geometry_coverage_fraction", 0, 1)
    resolution = _number(aeti.get("spatial_resolution_m"), "wapor_aeti.spatial_resolution_m", 0.001)
    usable = aeti.get("quality_status") == "SPATIAL_SUPPORT_AVAILABLE" and pixels >= 3 and fraction >= 0.5 and coverage >= 0.9
    return {
        "available": usable, "role": "ACTUAL_ET_AND_INTERCEPTION_CONTEXT",
        "source_id": source_id, "evidence_class": evidence_class,
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "period_days": days, "mean_mm_day": mean, "median_mm_day": median_value,
        "period_depth_mm": depth, "unit": "mm/day",
        "includes_interception": aeti.get("includes_interception") is True,
        "mapset_code": aeti.get("mapset_code"), "raster_code": aeti.get("raster_code"),
        "spatial_resolution_m": resolution, "valid_pixel_count": pixels,
        "valid_pixel_fraction": fraction, "geometry_coverage_fraction": coverage,
        "reason": None if usable else "WAPOR_AETI_SPATIAL_SUPPORT_INSUFFICIENT",
        "limitations": [
            "AETI includes soil evaporation, canopy transpiration and rainfall interception.",
            "AETI is not crop transpiration alone, an irrigation requirement or a direct soil-water measurement.",
        ],
    }


def _assess_wapor_gbwp(gbwp: dict | None, assessment_date: date) -> dict:
    if gbwp is None:
        return {"available": False, "role": "GROSS_BIOMASS_WATER_PRODUCTIVITY_CONTEXT", "reason": "WAPOR_GBWP_EVIDENCE_MISSING"}
    source_id, evidence_class = _source(gbwp, "wapor_gbwp")
    if evidence_class != "REMOTE_SENSING_ESTIMATE":
        raise FarmEvidenceAssessmentError("WaPOR GBWP must remain a remote-sensing estimate.")
    start = _iso_date(gbwp.get("period_start"), "wapor_gbwp.period_start")
    end = _iso_date(gbwp.get("period_end"), "wapor_gbwp.period_end")
    if start > end or end > assessment_date or gbwp.get("unit") != "kg/m3":
        raise FarmEvidenceAssessmentError("WaPOR GBWP period or unit is invalid.")
    mean = _number(gbwp.get("mean_kg_m3"), "wapor_gbwp.mean_kg_m3", 0)
    median_value = _number(gbwp.get("median_kg_m3"), "wapor_gbwp.median_kg_m3", 0)
    pixels = int(_number(gbwp.get("valid_pixel_count"), "wapor_gbwp.valid_pixel_count", 0))
    fraction = _number(gbwp.get("valid_pixel_fraction"), "wapor_gbwp.valid_pixel_fraction", 0, 1)
    coverage = _number(gbwp.get("geometry_coverage_fraction"), "wapor_gbwp.geometry_coverage_fraction", 0, 1)
    resolution = _number(gbwp.get("spatial_resolution_m"), "wapor_gbwp.spatial_resolution_m", 0.001)
    usable = gbwp.get("quality_status") == "SPATIAL_SUPPORT_AVAILABLE" and pixels >= 3 and fraction >= 0.5 and coverage >= 0.9
    return {
        "available": usable, "role": "GROSS_BIOMASS_WATER_PRODUCTIVITY_CONTEXT",
        "source_id": source_id, "evidence_class": evidence_class,
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "period_code": gbwp.get("period_code"), "mean_kg_m3": mean,
        "median_kg_m3": median_value, "unit": "kg/m3",
        "mapset_code": gbwp.get("mapset_code"), "raster_code": gbwp.get("raster_code"),
        "spatial_resolution_m": resolution, "valid_pixel_count": pixels,
        "valid_pixel_fraction": fraction, "geometry_coverage_fraction": coverage,
        "reason": None if usable else "WAPOR_GBWP_SPATIAL_SUPPORT_INSUFFICIENT",
        "limitations": [
            "GBWP is gross biomass water productivity, not marketable crop yield or economic return.",
            "It is a derived remote-sensing product, not field-measured water-use efficiency.",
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


SOILGRIDS_DEPTH_INTERVALS = (
    "0-5cm", "5-15cm", "15-30cm",
    "30-60cm", "60-100cm", "100-200cm",
)
SOILGRIDS_QUANTILES = ("Q0.05", "Q0.5", "Q0.95")


def _soilgrids_property_quantiles(
    property_data: dict,
    depth: str,
    label: str,
) -> tuple[dict, str]:
    if not isinstance(property_data, dict):
        raise FarmEvidenceAssessmentError(f"{label} must be an object.")
    if property_data.get("units") != "m3/m3":
        raise FarmEvidenceAssessmentError(f"{label}.units must be m3/m3.")
    depth_intervals = property_data.get("depth_intervals")
    if not isinstance(depth_intervals, dict):
        raise FarmEvidenceAssessmentError(f"{label}.depth_intervals must be an object.")
    depth_data = depth_intervals.get(depth)
    if depth_data is None:
        return {}, "MISSING"
    if not isinstance(depth_data, dict):
        raise FarmEvidenceAssessmentError(f"{label}.{depth} must be an object.")
    depth_status = _text(depth_data.get("status"), f"{label}.{depth}.status")
    if depth_status not in {
        "AVAILABLE", "PARTIAL", "PARTIAL_SPATIAL_SUPPORT", "UNAVAILABLE",
        "INVALID_QUANTILE_ORDER", "QUALITY_CONFLICTED",
    }:
        raise FarmEvidenceAssessmentError(f"{label}.{depth}.status is unsupported.")
    quantiles = depth_data.get("quantiles", {})
    if not isinstance(quantiles, dict):
        raise FarmEvidenceAssessmentError(f"{label}.{depth}.quantiles must be an object.")

    values = {}
    for quantile in SOILGRIDS_QUANTILES:
        item = quantiles.get(quantile)
        if item is None:
            continue
        if not isinstance(item, dict):
            raise FarmEvidenceAssessmentError(
                f"{label}.{depth}.{quantile} must be an object."
            )
        item_status = _text(
            item.get("status"), f"{label}.{depth}.{quantile}.status"
        )
        value = item.get("value_m3_m3")
        if item_status == "AVAILABLE":
            values[quantile] = _number(
                value, f"{label}.{depth}.{quantile}.value_m3_m3", 0, 1
            )
        elif value is not None:
            raise FarmEvidenceAssessmentError(
                f"{label}.{depth}.{quantile} cannot carry a value when not available."
            )

    if all(key in values for key in SOILGRIDS_QUANTILES):
        if not (
            values["Q0.05"] <= values["Q0.5"] <= values["Q0.95"]
        ):
            raise FarmEvidenceAssessmentError(
                f"{label}.{depth} prediction quantiles are not ordered."
            )
    if depth_status == "AVAILABLE" and len(values) != 3:
        raise FarmEvidenceAssessmentError(
            f"{label}.{depth} is marked AVAILABLE without all three quantiles."
        )
    return values, depth_status


def _assess_soilgrids(soilgrids: dict | None) -> dict:
    if soilgrids is None:
        return {
            "available": False,
            "role": "STATIC_SOIL_WATER_RETENTION_REFERENCE",
            "status": "UNAVAILABLE",
            "reason": "SOILGRIDS_EVIDENCE_MISSING",
        }
    source_id, evidence_class = _source(soilgrids, "soilgrids")
    if evidence_class != "MODEL_ESTIMATE":
        raise FarmEvidenceAssessmentError(
            "soilgrids.evidence_class must remain MODEL_ESTIMATE."
        )
    if _text(soilgrids.get("dataset_version"), "soilgrids.dataset_version") != "2.0":
        raise FarmEvidenceAssessmentError("Unsupported SoilGrids dataset version.")
    if soilgrids.get("operational_recommendation_allowed") is not False:
        raise FarmEvidenceAssessmentError(
            "SoilGrids evidence cannot authorize operational recommendations."
        )
    properties = soilgrids.get("properties")
    if not isinstance(properties, dict):
        raise FarmEvidenceAssessmentError("soilgrids.properties must be an object.")
    wv0033 = properties.get("wv0033")
    wv1500 = properties.get("wv1500")
    if not isinstance(wv0033, dict) or not isinstance(wv1500, dict):
        raise FarmEvidenceAssessmentError(
            "SoilGrids must preserve separate wv0033 and wv1500 properties."
        )
    if wv0033.get("interpretation") != "field_capacity_reference_at_33_kPa":
        raise FarmEvidenceAssessmentError("SoilGrids wv0033 interpretation is invalid.")
    if wv1500.get("interpretation") != "wilting_point_reference_at_1500_kPa":
        raise FarmEvidenceAssessmentError("SoilGrids wv1500 interpretation is invalid.")

    consistency = soilgrids.get("hydraulic_consistency_by_depth")
    if not isinstance(consistency, dict):
        raise FarmEvidenceAssessmentError(
            "soilgrids.hydraulic_consistency_by_depth must be an object."
        )

    depth_profiles = {}
    usable_depth_count = 0
    conflict_count = 0
    quality_conflict_depth_count = 0
    partial_spatial_support_depth_count = 0
    for depth in SOILGRIDS_DEPTH_INTERVALS:
        fc_values, fc_status = _soilgrids_property_quantiles(
            wv0033, depth, "soilgrids.wv0033"
        )
        wp_values, wp_status = _soilgrids_property_quantiles(
            wv1500, depth, "soilgrids.wv1500"
        )
        consistency_item = consistency.get(depth)
        if not isinstance(consistency_item, dict):
            consistency_status = "INCOMPLETE"
        else:
            consistency_status = _text(
                consistency_item.get("status"),
                f"soilgrids.hydraulic_consistency_by_depth.{depth}.status",
            )
        if consistency_status not in {
            "CONSISTENT_WV0033_ABOVE_WV1500",
            "PHYSICALLY_INCONSISTENT",
            "INCOMPLETE",
        }:
            raise FarmEvidenceAssessmentError(
                f"SoilGrids hydraulic consistency status is invalid for {depth}."
            )

        if (
            "Q0.5" in fc_values and "Q0.5" in wp_values
            and fc_values["Q0.5"] <= wp_values["Q0.5"]
            and consistency_status == "CONSISTENT_WV0033_ABOVE_WV1500"
        ):
            raise FarmEvidenceAssessmentError(
                f"SoilGrids median hydraulic ordering conflicts at {depth}."
            )
        if consistency_status == "PHYSICALLY_INCONSISTENT":
            conflict_count += 1
        if "QUALITY_CONFLICTED" in {fc_status, wp_status}:
            quality_conflict_depth_count += 1
        if "PARTIAL_SPATIAL_SUPPORT" in {fc_status, wp_status}:
            partial_spatial_support_depth_count += 1

        usable = (
            fc_status == "AVAILABLE"
            and wp_status == "AVAILABLE"
            and all(key in fc_values for key in SOILGRIDS_QUANTILES)
            and all(key in wp_values for key in SOILGRIDS_QUANTILES)
            and consistency_status == "CONSISTENT_WV0033_ABOVE_WV1500"
            and fc_values["Q0.5"] > wp_values["Q0.5"]
        )
        if usable:
            usable_depth_count += 1
        depth_profiles[depth] = {
            "available": usable,
            "field_capacity_reference_33kPa_m3_m3": fc_values,
            "wilting_point_reference_1500kPa_m3_m3": wp_values,
            "wv0033_status": fc_status,
            "wv1500_status": wp_status,
            "hydraulic_consistency_status": consistency_status,
        }

    if usable_depth_count == len(SOILGRIDS_DEPTH_INTERVALS):
        status = "AVAILABLE"
        reason = None
    elif usable_depth_count > 0:
        status = "PARTIAL"
        reason = (
            "SOILGRIDS_PROFILE_CONTAINS_QUALITY_CONFLICTS"
            if quality_conflict_depth_count
            else (
                "SOILGRIDS_PROFILE_CONTAINS_HYDRAULIC_CONFLICTS"
                if conflict_count
                else (
                    "SOILGRIDS_PROFILE_HAS_PARTIAL_SPATIAL_SUPPORT"
                    if partial_spatial_support_depth_count
                    else "SOILGRIDS_PROFILE_INCOMPLETE"
                )
            )
        )
    elif partial_spatial_support_depth_count > 0:
        status = "PARTIAL"
        reason = "SOILGRIDS_PROFILE_HAS_PARTIAL_SPATIAL_SUPPORT"
    else:
        has_quality_conflict = quality_conflict_depth_count > 0
        status = (
            "QUALITY_CONFLICTED"
            if conflict_count or has_quality_conflict
            else "UNAVAILABLE"
        )
        reason = (
            "SOILGRIDS_RASTER_METADATA_CONFLICT"
            if has_quality_conflict
            else (
                "SOIL_HYDRAULIC_ORDERING_CONFLICT"
                if conflict_count else "NO_COMPLETE_SOILGRIDS_DEPTH_INTERVALS"
            )
        )

    return {
        "available": usable_depth_count > 0,
        "role": "STATIC_SOIL_WATER_RETENTION_REFERENCE",
        "status": status,
        "reason": reason,
        "source_id": source_id,
        "evidence_class": evidence_class,
        "dataset_version": "2.0",
        "geometry_type": soilgrids.get("geometry_type"),
        "spatial_resolution": soilgrids.get("spatial_resolution"),
        "usable_depth_count": usable_depth_count,
        "expected_depth_count": len(SOILGRIDS_DEPTH_INTERVALS),
        "hydraulic_conflict_depth_count": conflict_count,
        "quality_conflict_depth_count": quality_conflict_depth_count,
        "partial_spatial_support_depth_count": partial_spatial_support_depth_count,
        "depth_profiles": depth_profiles,
        "root_zone_taw_calculated": False,
        "root_zone_hydraulic_reference_ready": False,
        "operational_use_allowed": False,
        "limitations": [
            "SoilGrids water-retention values are static model predictions, not field or laboratory measurements.",
            "33 kPa is a reference proxy for field capacity and 1500 kPa is a reference proxy for permanent wilting point; neither is locally verified.",
            "Prediction quantiles are marginal and must not be paired as independent joint probability samples.",
            "The farm crop's effective root depth and stage-specific water uptake have not yet been applied.",
            "No total available water, current root-zone depletion, effective rainfall or irrigation instruction is derived from this evidence.",
        ],
    }


def _assess_terrain(terrain: dict | None) -> dict:
    if terrain is None:
        return {
            "available": False,
            "role": "FARM_PLOT_TERRAIN_CONTEXT",
            "status": "UNAVAILABLE",
            "reason": "TERRAIN_DEM_EVIDENCE_MISSING",
        }
    if not isinstance(terrain, dict):
        raise FarmEvidenceAssessmentError("terrain must be an object.")
    source = terrain.get("source")
    if not isinstance(source, dict):
        raise FarmEvidenceAssessmentError("terrain.source must be an object.")
    source_id = _text(source.get("source_id"), "terrain.source.source_id")
    dataset = _text(source.get("dataset"), "terrain.source.dataset")
    version = _text(source.get("version"), "terrain.source.version")
    citation = _text(source.get("citation"), "terrain.source.citation")
    license_or_terms = _text(source.get("license_or_terms"), "terrain.source.license_or_terms")
    vertical_datum = _text(source.get("vertical_datum"), "terrain.source.vertical_datum")
    status = _text(terrain.get("status"), "terrain.status")
    if status not in {"AVAILABLE", "PARTIAL", "INSUFFICIENT_SPATIAL_SUPPORT"}:
        raise FarmEvidenceAssessmentError("terrain.status is unsupported.")
    if _text(terrain.get("evidence_class"), "terrain.evidence_class") != "REMOTE_SENSING_ESTIMATE":
        raise FarmEvidenceAssessmentError("Terrain DEM evidence must remain REMOTE_SENSING_ESTIMATE.")
    if terrain.get("operational_recommendation_allowed") is not False:
        raise FarmEvidenceAssessmentError("Terrain evidence cannot authorize operational recommendations.")
    if _text(terrain.get("vertical_unit"), "terrain.vertical_unit").lower() != "m":
        raise FarmEvidenceAssessmentError("Terrain elevation must use metres.")
    if _text(terrain.get("vertical_datum"), "terrain.vertical_datum") != vertical_datum:
        raise FarmEvidenceAssessmentError("Terrain vertical datum does not match source metadata.")
    geometry_type = _text(terrain.get("geometry_type"), "terrain.geometry_type")
    if geometry_type not in {"Polygon", "MultiPolygon"}:
        raise FarmEvidenceAssessmentError("Terrain summary must describe a farm polygon.")
    horizontal_crs = _text(terrain.get("horizontal_crs"), "terrain.horizontal_crs")
    resolution = _number(
        terrain.get("nominal_spatial_resolution_m"),
        "terrain.nominal_spatial_resolution_m",
        0.1,
        10000,
    )
    valid_count_raw = terrain.get("valid_pixel_count")
    inside_count_raw = terrain.get("inside_pixel_count")
    if (
        isinstance(valid_count_raw, bool) or not isinstance(valid_count_raw, int)
        or isinstance(inside_count_raw, bool) or not isinstance(inside_count_raw, int)
        or valid_count_raw < 0 or inside_count_raw < 0
    ):
        raise FarmEvidenceAssessmentError("Terrain pixel counts must be non-negative integers.")
    valid_count = valid_count_raw
    inside_count = inside_count_raw
    valid_fraction = _number(
        terrain.get("valid_pixel_fraction"), "terrain.valid_pixel_fraction", 0, 1
    )
    geometry_coverage_fraction = _number(
        terrain.get("geometry_coverage_fraction"),
        "terrain.geometry_coverage_fraction",
        0,
        1,
    )
    if valid_count > inside_count or (
        inside_count > 0 and not math.isclose(valid_fraction, valid_count / inside_count, rel_tol=1e-3, abs_tol=1e-3)
    ):
        raise FarmEvidenceAssessmentError("Terrain valid-pixel counts and fraction are inconsistent.")
    if status in {"AVAILABLE", "PARTIAL"} and valid_count < 9:
        raise FarmEvidenceAssessmentError("Usable terrain summaries require at least nine valid pixels.")
    if status == "AVAILABLE" and (
        valid_fraction < 0.8 or geometry_coverage_fraction < 0.99
    ):
        raise FarmEvidenceAssessmentError(
            "AVAILABLE terrain status requires at least 80% valid pixels and 99% polygon coverage."
        )
    if status == "PARTIAL" and (
        valid_fraction >= 0.8 and geometry_coverage_fraction >= 0.99
    ):
        raise FarmEvidenceAssessmentError("PARTIAL terrain status conflicts with its spatial support fractions.")
    slope_count_raw = terrain.get("slope_valid_pixel_count", valid_count)
    if (
        isinstance(slope_count_raw, bool) or not isinstance(slope_count_raw, int)
        or slope_count_raw < 0 or slope_count_raw > valid_count
    ):
        raise FarmEvidenceAssessmentError("Terrain slope-valid pixel count is invalid.")
    if status in {"AVAILABLE", "PARTIAL"} and slope_count_raw < 9:
        raise FarmEvidenceAssessmentError("Usable terrain slope requires at least nine valid neighbouring pixels.")
    elevation = terrain.get("elevation_m")
    slope_degrees = terrain.get("slope_degrees")
    slope_percent = terrain.get("slope_percent")
    if status in {"AVAILABLE", "PARTIAL"}:
        if not isinstance(elevation, dict) or not isinstance(slope_degrees, dict) or not isinstance(slope_percent, dict):
            raise FarmEvidenceAssessmentError("Terrain elevation and slope statistics are required.")
        elevation_values = {
            key: _number(elevation.get(key), f"terrain.elevation_m.{key}")
            for key in ("minimum", "median", "mean", "maximum")
        }
        if not elevation_values["minimum"] <= elevation_values["median"] <= elevation_values["maximum"]:
            raise FarmEvidenceAssessmentError("Terrain elevation statistics are not ordered.")
        if not elevation_values["minimum"] <= elevation_values["mean"] <= elevation_values["maximum"]:
            raise FarmEvidenceAssessmentError("Terrain mean elevation is outside its extrema.")
        slope_values = {
            key: _number(slope_degrees.get(key), f"terrain.slope_degrees.{key}", 0, 90)
            for key in ("minimum", "median", "p90", "maximum")
        }
        if not slope_values["minimum"] <= slope_values["median"] <= slope_values["p90"] <= slope_values["maximum"]:
            raise FarmEvidenceAssessmentError("Terrain slope-degree statistics are not ordered.")
        slope_percent_values = {
            key: _number(slope_percent.get(key), f"terrain.slope_percent.{key}", 0, 1000)
            for key in ("median", "p90", "maximum")
        }
        if not slope_percent_values["median"] <= slope_percent_values["p90"] <= slope_percent_values["maximum"]:
            raise FarmEvidenceAssessmentError("Terrain slope-percent statistics are not ordered.")
        for key in ("median", "p90", "maximum"):
            expected_percent = math.tan(math.radians(slope_values[key])) * 100.0
            if not math.isclose(
                slope_percent_values[key], expected_percent, rel_tol=0.02, abs_tol=0.2
            ):
                raise FarmEvidenceAssessmentError(
                    f"Terrain slope percent and degree values conflict for {key}."
                )
    else:
        elevation_values = None
        slope_values = None
        slope_percent_values = None
    return {
        "available": status in {"AVAILABLE", "PARTIAL"},
        "role": "FARM_PLOT_TERRAIN_CONTEXT",
        "status": status,
        "source_id": source_id,
        "dataset": dataset,
        "version": version,
        "citation": citation,
        "license_or_terms": license_or_terms,
        "vertical_datum": vertical_datum,
        "horizontal_crs": horizontal_crs,
        "nominal_spatial_resolution_m": resolution,
        "valid_pixel_count": valid_count,
        "inside_pixel_count": inside_count,
        "valid_pixel_fraction": valid_fraction,
        "geometry_coverage_fraction": geometry_coverage_fraction,
        "elevation_m": elevation_values,
        "slope_degrees": slope_values,
        "slope_percent": slope_percent_values,
        "flow_direction_calculated": False,
        "flow_accumulation_calculated": False,
        "catchment_delimited": False,
        "flash_flood_risk_assessed": False,
        "operational_recommendation_allowed": False,
        "limitations": [
            "DEM elevation and slope are remote-sensing estimates, not a land survey.",
            "A DEM slope summary does not establish field drainage or catchment response.",
            "Terrain evidence alone cannot predict flash floods or authorize irrigation.",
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
    farm_latitude = (
        None if farm.get("latitude") is None
        else _number(farm.get("latitude"), "farm.latitude", -90, 90)
    )
    farm_longitude = (
        None if farm.get("longitude") is None
        else _number(farm.get("longitude"), "farm.longitude", -180, 180)
    )
    historical_weather = _assess_historical_weather(
        payload.get("historical_weather"),
        assessment_date,
        timezone_name,
        farm_latitude,
        farm_longitude,
    )
    balance = _assess_water_balance(
        payload.get("water_balance"), assessment_date, operations, farm_timezone
    )
    sentinel = _assess_sentinel(
        payload.get("sentinel2"), assessment_date, farm_timezone
    )
    wapor = _assess_wapor(payload.get("wapor"), assessment_date)
    wapor_aeti = _assess_wapor_aeti(payload.get("wapor_aeti"), assessment_date)
    wapor_gbwp = _assess_wapor_gbwp(payload.get("wapor_gbwp"), assessment_date)
    calendar = _assess_calendar(payload.get("calendar"), crop_code)
    soil = _assess_soilgrids(payload.get("soilgrids"))
    terrain = _assess_terrain(payload.get("terrain"))
    try:
        crop_phenology = resolve_crop_phenology(
            crop_code,
            farm.get("planting_date_iso"),
            assessment_date,
        )
        stage_windows_by_code = crop_phenology.get("stage_windows_by_code") or {}
        stage_climate_context = {
            "current_stage": aggregate_stage_climate(
                crop_phenology.get("stage_window"),
                historical_weather,
                assessment_date,
            ),
            "mid_season": aggregate_stage_climate(
                stage_windows_by_code.get("MID_SEASON"),
                historical_weather,
                assessment_date,
            ),
            "late_season": aggregate_stage_climate(
                stage_windows_by_code.get("LATE_SEASON"),
                historical_weather,
                assessment_date,
            ),
            "aggregation_scope": "MID_AND_LATE_SEASON_REFERENCE_WINDOWS",
            "operational_use_allowed": False,
        }
        climate_adjusted_crop_coefficients = assess_climate_adjusted_crop_coefficients(
            crop_code,
            stage_climate_context,
        )
        soil_capacity = build_crop_soil_capacity_reference(
            crop_code, soil if soil.get("available") else None
        )
    except CropSoilCapacityError as exc:
        raise FarmEvidenceAssessmentError(
            f"Unable to build crop-soil capacity reference: {exc}"
        ) from exc

    except CropPhenologyError as exc:
        raise FarmEvidenceAssessmentError(
            f"Unable to resolve crop phenology reference: {exc}"
        ) from exc

    except StageClimateAggregationError as exc:
        raise FarmEvidenceAssessmentError(
            f"Unable to aggregate crop stage climate context: {exc}"
        ) from exc

    except CropKcClimateAssessmentError as exc:
        raise FarmEvidenceAssessmentError(
            f"Unable to assess climate-adjusted crop coefficients: {exc}"
        ) from exc

    climate_adjusted_crop_coefficients["farm_id"] = farm_id
    climate_adjusted_crop_coefficients["assessment_date"] = assessment_date.isoformat()

    available = [
        item for item in (weather, historical_weather, balance, sentinel, wapor, wapor_aeti, wapor_gbwp, calendar, soil, terrain)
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
            "historical_weather": historical_weather,
            "root_zone_water_balance": balance,
            "sentinel2": sentinel,
            "wapor": wapor,
            "wapor_aeti": wapor_aeti,
            "wapor_gbwp": wapor_gbwp,
            "crop_calendar": calendar,
            "soilgrids": soil,
            "terrain": terrain,
            "soil_capacity_reference": soil_capacity,
            "crop_phenology": crop_phenology,
            "stage_climate_context": stage_climate_context,
            "climate_adjusted_crop_coefficients": climate_adjusted_crop_coefficients,
        },
        "cross_source_policy": {
            "provider_values_averaged": False,
            "satellite_indices_used_as_root_zone_moisture": False,
            "soilgrids_used_as_field_measurement": False,
            "soilgrids_quantiles_averaged": False,
            "root_zone_taw_derived_from_soilgrids": False,
            "crop_root_depth_reference_used_as_stage_specific": False,
            "soil_capacity_reference_used_as_current_root_zone_state": False,
            "historical_reanalysis_used_as_weather_station": False,
            "historical_raw_precipitation_used_as_effective_rainfall": False,
            "historical_et0_recalculation_used_as_independent_validation": False,
            "crop_phenology_reference_used_as_observed_stage": False,
            "kc_reference_range_used_as_operational_value": False,
            "stage_climate_means_require_complete_stage_period": True,
            "stage_climate_context_used_as_operational_value": False,
            "provisional_stage_climate_used_for_kc_adjustment": False,
            "crop_height_reference_treated_as_measured": False,
            "climate_adjusted_kc_used_as_operational_value": False,
            "calendar_used_as_irrigation_instruction": False,
            "operational_irrigation_instruction_allowed": False,
            "wapor_aeti_used_as_crop_transpiration_or_irrigation_requirement": False,
            "wapor_gbwp_used_as_marketable_yield_or_economic_return": False,
            "wapor_products_averaged_or_substituted": False,
            "reason": "This endpoint assesses context only; quantitative irrigation release remains subject to the separate agronomic evidence gate.",
        },
    }
