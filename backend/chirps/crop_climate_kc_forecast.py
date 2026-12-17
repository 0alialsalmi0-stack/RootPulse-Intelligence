"""Build a per-day FAO-56 climate-adjusted Kc envelope from farm-bound forecast data."""
from __future__ import annotations

from datetime import date, timedelta
import math

from crop_reference_catalog import CropReferenceError, load_crop_catalog
from fao56_kc_adjustment import Fao56KcAdjustmentError, adjust_fao56_kc_for_climate


class CropClimateKcForecastError(ValueError):
    """Raised when a forecast cannot be safely bound to the assessed farm."""


def _finite_coordinate(value, name, minimum, maximum):
    if isinstance(value, bool):
        raise CropClimateKcForecastError(f"{name} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CropClimateKcForecastError(f"{name} must be numeric.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise CropClimateKcForecastError(f"{name} is outside its valid coordinate range.")
    return number


def _parameter_values(parameter, name):
    if parameter is None:
        return []
    if not isinstance(parameter, dict):
        raise CropClimateKcForecastError(f"{name} must be a crop reference parameter.")
    if parameter.get("value") is not None:
        raw = [parameter["value"]]
    elif isinstance(parameter.get("values"), list):
        raw = parameter["values"]
    elif isinstance(parameter.get("range"), dict):
        raw = [parameter["range"].get("min"), parameter["range"].get("max")]
    elif isinstance(parameter.get("range"), (list, tuple)):
        raw = list(parameter["range"])
    else:
        return []
    values = []
    for value in raw:
        if isinstance(value, bool):
            raise CropClimateKcForecastError(f"{name} contains a boolean.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise CropClimateKcForecastError(f"{name} contains a non-numeric value.") from exc
        if not math.isfinite(number) or not 0 <= number <= 3:
            raise CropClimateKcForecastError(f"{name} is outside the supported Kc range.")
        values.append(number)
    return sorted(set(values))


def _variants(crop: dict) -> list[dict]:
    scenarios = crop.get("management_scenarios") or []
    if not scenarios:
        return [{
            "id": None,
            "kc_mid": crop.get("kc_mid"),
            "kc_end": crop.get("kc_end"),
            "crop_height_m": crop.get("crop_height_m"),
        }]
    return [
        {
            "id": scenario.get("id"),
            "kc_mid": scenario.get("kc_mid", crop.get("kc_mid")),
            "kc_end": scenario.get("kc_end", crop.get("kc_end")),
            "crop_height_m": scenario.get("crop_height_m", crop.get("crop_height_m")),
        }
        for scenario in scenarios
        if isinstance(scenario, dict)
    ]


def _height_range(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, dict):
        low, high = value.get("min"), value.get("max")
    else:
        low = high = value
    try:
        low, high = float(low), float(high)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(low) or not math.isfinite(high) or low > high:
        return None
    return {"min": low, "max": high}


def _combine(ranges: list[dict]) -> dict | None:
    if not ranges:
        return None
    return {
        "min": round(min(item["min"] for item in ranges), 6),
        "max": round(max(item["max"] for item in ranges), 6),
        "units": "dimensionless",
    }


def build_crop_climate_kc_forecast(
    crop_code: str,
    forecast: dict | None,
    *,
    farm_latitude: float,
    farm_longitude: float,
    farm_timezone: str,
    assessment_date: date,
) -> dict:
    """Validate a farm-bound forecast and calculate daily adjusted Kc_mid/Kc_end.

    Missing/partial hourly-derived daily climate inputs remain unavailable.
    This is an evidence layer only and never authorizes operational irrigation.
    """
    unavailable = {
        "status": "UNAVAILABLE",
        "crop_code": crop_code,
        "daily": [],
        "operational_use_allowed": False,
    }
    if forecast is None:
        return {**unavailable, "reason": "FORECAST_NOT_SUPPLIED"}
    if not isinstance(forecast, dict):
        raise CropClimateKcForecastError("weather_forecast must be an object.")
    if forecast.get("source_id") != "open_meteo_forecast":
        raise CropClimateKcForecastError("Unexpected crop climate forecast source.")
    if forecast.get("freshness") != "FRESH" or forecast.get("cache_status") == "STALE_CACHE":
        return {**unavailable, "reason": "FORECAST_NOT_FRESH"}
    if forecast.get("operational_recommendation_allowed") is not False:
        raise CropClimateKcForecastError("Forecast cannot authorize operational recommendations.")

    if farm_latitude is None or farm_longitude is None:
        raise CropClimateKcForecastError(
            "Farm coordinates are required to bind climate-adjustment forecast evidence."
        )
    requested_latitude = _finite_coordinate(
        forecast.get("requested_latitude"), "weather_forecast.requested_latitude", -90, 90
    )
    requested_longitude = _finite_coordinate(
        forecast.get("requested_longitude"), "weather_forecast.requested_longitude", -180, 180
    )
    if (
        abs(requested_latitude - farm_latitude) > 1e-6
        or abs(requested_longitude - farm_longitude) > 1e-6
    ):
        raise CropClimateKcForecastError("Forecast coordinates do not match the assessed farm.")
    if forecast.get("timezone") != farm_timezone:
        raise CropClimateKcForecastError("Forecast timezone does not match the assessed farm.")
    aggregation = forecast.get("hourly_climate_aggregation")
    if (
        not isinstance(aggregation, dict)
        or aggregation.get("source_id") != "open_meteo_forecast_hourly"
        or aggregation.get("method") != "LOCAL_DAY_MIN_RH_AND_ARITHMETIC_MEAN_10M_WIND"
        or aggregation.get("timezone") != farm_timezone
    ):
        raise CropClimateKcForecastError("Forecast hourly climate aggregation provenance is invalid.")
    units = forecast.get("units")
    if (
        not isinstance(units, dict)
        or units.get("relative_humidity_2m_min_from_hourly") != "%"
        or units.get("wind_speed_10m_mean_from_hourly") != "m/s"
    ):
        raise CropClimateKcForecastError("Forecast climate input units are invalid.")

    records = forecast.get("records")
    if not isinstance(records, list) or not 1 <= len(records) <= 7:
        raise CropClimateKcForecastError("Forecast must contain 1 to 7 daily records.")
    record_dates = []
    for record in records:
        if not isinstance(record, dict):
            raise CropClimateKcForecastError("Forecast daily record must be an object.")
        try:
            record_date = date.fromisoformat(record.get("date"))
        except (TypeError, ValueError) as exc:
            raise CropClimateKcForecastError("Forecast record date must use YYYY-MM-DD.") from exc
        if record_date < assessment_date or record_date > assessment_date + timedelta(days=7):
            raise CropClimateKcForecastError("Forecast record date is outside the assessment horizon.")
        record_dates.append(record_date)
    if record_dates != sorted(set(record_dates)):
        raise CropClimateKcForecastError("Forecast record dates must be unique and ordered.")

    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise CropClimateKcForecastError("Crop reference catalogue is unavailable.") from exc
    normalized_crop_code = crop_code.strip().upper() if isinstance(crop_code, str) else ""
    crop = next((item for item in catalog.get("crops", []) if item.get("code") == normalized_crop_code), None)
    if crop is None:
        return {**unavailable, "reason": "CROP_NOT_IN_REFERENCE_CATALOGUE"}

    variants = _variants(crop)
    daily = []
    for record in records:
        day = record["date"]
        if record.get("climate_input_status") != "COMPLETE_LOCAL_DAY_HOURLY_AGGREGATE":
            daily.append({
                "date": day,
                "status": "CLIMATE_INPUTS_INCOMPLETE",
                "reason": record.get("climate_input_status", "CLIMATE_INPUT_STATUS_MISSING"),
                "kc_mid_adjusted_range": None,
                "kc_end_adjusted_range": None,
                "operational_use_allowed": False,
            })
            continue

        humidity = record.get("relative_humidity_2m_min_from_hourly")
        wind = record.get("wind_speed_10m_mean_from_hourly")
        mid_ranges, end_ranges, adjustments = [], [], []
        excluded = []
        for variant in variants:
            heights = _height_range(variant.get("crop_height_m"))
            mid_values = _parameter_values(variant.get("kc_mid"), "kc_mid")
            end_values = _parameter_values(variant.get("kc_end"), "kc_end")
            if heights is None or not mid_values or not end_values:
                excluded.append(variant.get("id"))
                continue
            try:
                adjusted = adjust_fao56_kc_for_climate(
                    kc_mid={"min": min(mid_values), "max": max(mid_values)},
                    kc_end={"min": min(end_values), "max": max(end_values)},
                    crop_height_m=heights,
                    wind_speed_10m_mean_m_s=wind,
                    relative_humidity_2m_min_percent=humidity,
                )
            except Fao56KcAdjustmentError as exc:
                excluded.append({"scenario_id": variant.get("id"), "reason": str(exc)})
                continue
            mid_ranges.append(adjusted["kc_mid_adjusted_range"])
            end_ranges.append(adjusted["kc_end_adjusted_range"])
            adjustments.append(adjusted["adjustment_delta"])

        if not mid_ranges or not end_ranges:
            daily.append({
                "date": day,
                "status": "FAO56_CLIMATE_ADJUSTMENT_UNAVAILABLE",
                "reason": "NO_CROP_MANAGEMENT_VARIANT_WITHIN_FAO56_ADJUSTMENT_DOMAIN",
                "excluded_management_variants": excluded,
                "kc_mid_adjusted_range": None,
                "kc_end_adjusted_range": None,
                "operational_use_allowed": False,
            })
            continue
        daily.append({
            "date": day,
            "status": "ADJUSTED",
            "equation": "FAO56_EQ_62",
            "wind_conversion": "FAO56_EQ_47_LOG_PROFILE_10M_TO_2M",
            "relative_humidity_2m_min_percent": humidity,
            "wind_speed_10m_mean_m_s": wind,
            "kc_mid_adjusted_range": _combine(mid_ranges),
            "kc_end_adjusted_range": _combine(end_ranges),
            "adjustment_delta": {
                "min": min(item["min"] for item in adjustments),
                "max": max(item["max"] for item in adjustments),
                "units": "dimensionless",
            },
            "management_variants_excluded": excluded,
            "crop_height_source": "VERSIONED_CROP_REFERENCE_NOT_LIVE_CANOPY_OBSERVATION",
            "operational_use_allowed": False,
        })

    return {
        "status": "AVAILABLE" if any(item["status"] == "ADJUSTED" for item in daily) else "PARTIAL_OR_UNAVAILABLE",
        "crop_code": crop_code,
        "source_id": forecast.get("source_id"),
        "source_attribution": forecast.get("attribution"),
        "data_license": forecast.get("data_license"),
        "forecast_timezone": forecast.get("timezone"),
        "equation": "FAO56_EQ_62",
        "wind_conversion": "FAO56_EQ_47_LOG_PROFILE_10M_TO_2M",
        "daily": daily,
        "reference_crop_height_is_not_measured_canopy_height": True,
        "operational_use_allowed": False,
    }
