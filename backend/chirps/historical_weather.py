"""Historical ERA5-Seamless weather evidence with explicit model provenance.

ERA5-Seamless is a gridded reanalysis product, not an in-field weather-station
measurement. The adapter preserves missing values and never labels raw
precipitation as effective rainfall.
"""
from __future__ import annotations

import math
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

from fao56_pm import Fao56Et0Error, calculate_fao56_et0_daily
from open_meteo_access import OpenMeteoAccessError, resolve_open_meteo_access
from open_meteo_response_cache import (
    build_response_cache_key,
    get_fresh_response,
    store_response,
)
from weather_forecast import SQLiteForecastCache


HISTORICAL_WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
MAX_INTERVAL_DAYS = 366
REANALYSIS_PUBLICATION_DELAY_DAYS = 5
HISTORICAL_RESPONSE_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
MODEL_ID = "era5_seamless"
HISTORICAL_HTTP_MAX_ATTEMPTS = 3
HISTORICAL_HTTP_RETRY_DELAYS_SECONDS = (1.0, 2.0)
HISTORICAL_RETRYABLE_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}


def _get_historical_response(client, url, params, headers):
    """Retry only transient transport and retryable HTTP failures."""
    for attempt in range(HISTORICAL_HTTP_MAX_ATTEMPTS):
        try:
            response = client.get(
                url,
                params=params,
                timeout=(15, 45),
                headers=headers,
            )
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            retryable = (
                isinstance(exc, (requests.Timeout, requests.ConnectionError))
                or status in HISTORICAL_RETRYABLE_HTTP_STATUSES
            )
            if not retryable or attempt >= HISTORICAL_HTTP_MAX_ATTEMPTS - 1:
                raise
            time.sleep(HISTORICAL_HTTP_RETRY_DELAYS_SECONDS[attempt])



DAILY_VARIABLES = (
    "temperature_2m_mean",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "et0_fao_evapotranspiration",
    "relative_humidity_2m_mean",
    "relative_humidity_2m_max",
    "relative_humidity_2m_min",
    "wind_speed_10m_mean",
    "wind_speed_10m_max",
    "shortwave_radiation_sum",
)

EXPECTED_UNITS = {
    "temperature_2m_mean": "°C",
    "temperature_2m_max": "°C",
    "temperature_2m_min": "°C",
    "precipitation_sum": "mm",
    "et0_fao_evapotranspiration": "mm",
    "relative_humidity_2m_mean": "%",
    "relative_humidity_2m_max": "%",
    "relative_humidity_2m_min": "%",
    "wind_speed_10m_mean": "m/s",
    "wind_speed_10m_max": "m/s",
    "shortwave_radiation_sum": "MJ/m²",
}

NORMALIZED_UNITS = {
    "temperature_2m_mean": "°C",
    "temperature_2m_max": "°C",
    "temperature_2m_min": "°C",
    "precipitation_sum": "mm/day",
    "et0_fao_evapotranspiration": "mm/day",
    "relative_humidity_2m_mean": "%",
    "relative_humidity_2m_max": "%",
    "relative_humidity_2m_min": "%",
    "wind_speed_10m_mean": "m/s",
    "wind_speed_10m_max": "m/s",
    "shortwave_radiation_sum": "MJ/m²/day",
}

BOUNDS = {
    "temperature_2m_mean": (-70.0, 65.0),
    "temperature_2m_max": (-60.0, 65.0),
    "temperature_2m_min": (-70.0, 60.0),
    "precipitation_sum": (0.0, 1000.0),
    "et0_fao_evapotranspiration": (0.0, 25.0),
    "relative_humidity_2m_mean": (0.0, 100.0),
    "relative_humidity_2m_max": (0.0, 100.0),
    "relative_humidity_2m_min": (0.0, 100.0),
    "wind_speed_10m_mean": (0.0, 100.0),
    "wind_speed_10m_max": (0.0, 100.0),
    "shortwave_radiation_sum": (0.0, 60.0),
}


class HistoricalWeatherError(RuntimeError):
    """Raised when historical reanalysis cannot be retrieved or validated."""


def _finite(value, name, minimum=None, maximum=None):
    if value is None:
        return None
    if isinstance(value, bool):
        raise HistoricalWeatherError(f"{name} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalWeatherError(f"{name} is not numeric.") from exc
    if not math.isfinite(number):
        raise HistoricalWeatherError(f"{name} is not finite.")
    if minimum is not None and number < minimum:
        raise HistoricalWeatherError(f"{name} is below its valid range.")
    if maximum is not None and number > maximum:
        raise HistoricalWeatherError(f"{name} is above its valid range.")
    return number


def _validate_coordinates(latitude, longitude):
    latitude = _finite(latitude, "latitude", -90.0, 90.0)
    longitude = _finite(longitude, "longitude", -180.0, 180.0)
    return latitude, longitude


def _wind_10m_to_2m(wind_speed_10m_m_s):
    """FAO-56 logarithmic wind-profile conversion, Eq. 47."""
    factor = 4.87 / math.log(67.8 * 10.0 - 5.42)
    return wind_speed_10m_m_s * factor


def _calculate_daily_pm(record, elevation_m, latitude_deg):
    required = (
        "temperature_2m_max",
        "temperature_2m_min",
        "relative_humidity_2m_max",
        "relative_humidity_2m_min",
        "wind_speed_10m_mean",
        "shortwave_radiation_sum",
    )
    if any(record.get(key) is None for key in required) or elevation_m is None:
        return {
            "et0_fao56_daily_aggregates_mm_day": None,
            "et0_comparison_delta_mm_day": None,
            "et0_comparison_status": "MISSING_REQUIRED_WEATHER_INPUTS",
        }

    try:
        day = date.fromisoformat(record["date"])
        wind_2m = _wind_10m_to_2m(record["wind_speed_10m_mean"])
        derived = calculate_fao56_et0_daily(
            tmax_c=record["temperature_2m_max"],
            tmin_c=record["temperature_2m_min"],
            rhmax_percent=record["relative_humidity_2m_max"],
            rhmin_percent=record["relative_humidity_2m_min"],
            wind_speed_2m_m_s=wind_2m,
            solar_radiation_mj_m2_day=record["shortwave_radiation_sum"],
            elevation_m=elevation_m,
            latitude_deg=latitude_deg,
            day_of_year=day.timetuple().tm_yday,
        )
    except (ValueError, Fao56Et0Error) as exc:
        return {
            "et0_fao56_daily_aggregates_mm_day": None,
            "et0_comparison_delta_mm_day": None,
            "et0_comparison_status": "FAO56_RECALCULATION_UNAVAILABLE",
            "et0_recalculation_note": str(exc),
        }

    provider_et0 = record.get("et0_fao_evapotranspiration")
    recalculated = derived["et0_mm_day"]
    return {
        "et0_fao56_daily_aggregates_mm_day": recalculated,
        "et0_comparison_delta_mm_day": (
            None if provider_et0 is None else recalculated - provider_et0
        ),
        "et0_comparison_status": (
            "PROVIDER_VALUE_MISSING"
            if provider_et0 is None
            else "DIFFERENCE_REPORTED_NOT_VALIDATION"
        ),
        "et0_recalculation_method": derived["method"],
        "wind_speed_2m_derived_m_s": wind_2m,
    }


def fetch_historical_weather(
    latitude,
    longitude,
    start_date: date,
    end_date: date,
    *,
    session=None,
    cache=None,
    now: datetime | None = None,
    timezone_name: str = "auto",
):
    """Fetch ERA5-Seamless daily reanalysis and a transparent daily FAO-56 cross-check.

    The FAO-56 recalculation uses daily aggregated reanalysis inputs and is
    diagnostic only. It is not independent ground truth and is not a local
    validation of the provider ET0 series.
    """
    latitude, longitude = _validate_coordinates(latitude, longitude)
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise ValueError("start_date and end_date must be date values.")
    if end_date < start_date:
        raise ValueError("end_date must not be earlier than start_date.")
    interval_days = (end_date - start_date).days + 1
    if interval_days > MAX_INTERVAL_DAYS:
        raise ValueError(f"Date interval must not exceed {MAX_INTERVAL_DAYS} days.")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    if end_date > now.astimezone(timezone.utc).date():
        raise ValueError("Historical weather end_date cannot be in the future.")

    try:
        access = resolve_open_meteo_access("historical")
    except OpenMeteoAccessError as exc:
        raise HistoricalWeatherError(str(exc)) from exc

    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise ValueError("timezone_name must be 'auto' or a valid IANA time zone.")
    if timezone_name != "auto":
        try:
            ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone_name must be 'auto' or a valid IANA time zone.") from exc

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": timezone_name,
        "wind_speed_unit": "ms",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
        "models": MODEL_ID,
    }
    params.update(access["params"])
    try:
        cache_store = cache if cache is not None else (
            SQLiteForecastCache() if session is None else None
        )
    except (OSError, sqlite3.Error):
        cache_store = None
    cache_key = build_response_cache_key("historical_era5", access["url"], params)
    cached = get_fresh_response(
        cache_store, cache_key, now, HISTORICAL_RESPONSE_CACHE_TTL_SECONDS
    )
    if cached is not None:
        payload, retrieved_at_utc = cached
        cache_status = "FRESH_CACHE"
    else:
        client = session or requests.Session()
        try:
            response = _get_historical_response(
                client,
                access["url"],
                params,
                {
                    "Accept": "application/json",
                    "User-Agent": "RootPulse-Intelligence/1.0",
                },
            )
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise HistoricalWeatherError(
                f"Open-Meteo historical weather request failed ({type(exc).__name__})."
            ) from exc
        cache_status = "NETWORK" if cache_store is not None else "DISABLED"
        retrieved_at_utc = now.astimezone(timezone.utc).isoformat()

    if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
        raise HistoricalWeatherError("Historical weather response has no daily object.")
    units = payload.get("daily_units") or {}
    for variable, expected in EXPECTED_UNITS.items():
        if units.get(variable) != expected:
            raise HistoricalWeatherError(
                f"Unsupported or missing unit for {variable}: {units.get(variable)!r}"
            )

    daily = payload["daily"]
    dates = daily.get("time")
    if not isinstance(dates, list):
        raise HistoricalWeatherError("Historical weather dates are missing.")
    arrays = {}
    for variable in DAILY_VARIABLES:
        values = daily.get(variable)
        if not isinstance(values, list) or len(values) != len(dates):
            raise HistoricalWeatherError(
                f"Historical weather array {variable} is missing or inconsistent."
            )
        arrays[variable] = values

    returned_latitude = _finite(payload.get("latitude"), "returned latitude", -90, 90)
    returned_longitude = _finite(payload.get("longitude"), "returned longitude", -180, 180)
    elevation = _finite(payload.get("elevation"), "returned elevation", -500, 6000)
    returned_timezone = payload.get("timezone")
    if not isinstance(returned_timezone, str) or not returned_timezone.strip():
        raise HistoricalWeatherError("Historical weather timezone is missing.")
    if timezone_name != "auto" and returned_timezone != timezone_name:
        raise HistoricalWeatherError("Historical weather returned an unexpected time zone.")

    by_date = {}
    for index, day_text in enumerate(dates):
        try:
            day = date.fromisoformat(day_text)
        except (TypeError, ValueError) as exc:
            raise HistoricalWeatherError(
                f"Invalid historical weather date: {day_text!r}"
            ) from exc
        if day < start_date or day > end_date or day.isoformat() in by_date:
            raise HistoricalWeatherError("Historical weather returned an out-of-range or duplicate date.")

        record = {"date": day.isoformat()}
        for variable, (minimum, maximum) in BOUNDS.items():
            record[variable] = _finite(
                arrays[variable][index], variable, minimum, maximum
            )
        if (
            record["temperature_2m_min"] is not None
            and record["temperature_2m_max"] is not None
            and record["temperature_2m_min"] > record["temperature_2m_max"]
        ):
            raise HistoricalWeatherError("Daily minimum temperature exceeds maximum.")
        if (
            record["relative_humidity_2m_min"] is not None
            and record["relative_humidity_2m_max"] is not None
            and record["relative_humidity_2m_min"] > record["relative_humidity_2m_max"]
        ):
            raise HistoricalWeatherError("Daily minimum relative humidity exceeds maximum.")
        if (
            record["wind_speed_10m_mean"] is not None
            and record["wind_speed_10m_max"] is not None
            and record["wind_speed_10m_mean"] > record["wind_speed_10m_max"] + 1e-6
        ):
            raise HistoricalWeatherError("Daily mean wind speed exceeds daily maximum.")
        record.update(_calculate_daily_pm(record, elevation, returned_latitude))
        by_date[day.isoformat()] = record

    expected_dates = [
        start_date + timedelta(days=index)
        for index in range(interval_days)
    ]
    missing_dates = [
        day.isoformat() for day in expected_dates
        if day.isoformat() not in by_date
    ]
    records = []
    missing_variables = set()
    for day in expected_dates:
        record = by_date.get(day.isoformat())
        if record is None:
            record = {
                "date": day.isoformat(),
                "record_status": "MISSING_DATE",
                **{variable: None for variable in DAILY_VARIABLES},
                "et0_fao56_daily_aggregates_mm_day": None,
                "et0_comparison_delta_mm_day": None,
                "et0_comparison_status": "MISSING_DATE",
            }
        else:
            record["record_status"] = (
                "COMPLETE" if all(record.get(name) is not None for name in DAILY_VARIABLES)
                else "PARTIAL"
            )
        for variable in DAILY_VARIABLES:
            if record.get(variable) is None:
                missing_variables.add(variable)
        records.append(record)

    age_cutoff = now.astimezone(timezone.utc).date() - timedelta(
        days=REANALYSIS_PUBLICATION_DELAY_DAYS
    )
    recency_status = (
        "WITHIN_EXPECTED_PUBLICATION_DELAY"
        if end_date > age_cutoff
        else "PAST_EXPECTED_PUBLICATION_DELAY"
    )

    result = {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "provider": "Open-Meteo",
        "dataset": "ERA5-Seamless reanalysis (ERA5 + ERA5-Land)",
        "model_id": MODEL_ID,
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "grid_cell_latitude": returned_latitude,
        "grid_cell_longitude": returned_longitude,
        "grid_elevation_m": elevation,
        "spatial_resolution_degrees": None,
        "spatial_resolution_note": (
            "ERA5-Seamless combines datasets with different grid resolutions; "
            "there is no single resolution for all returned variables."
        ),
        "timezone": returned_timezone,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "retrieved_at_utc": retrieved_at_utc,
        "cache_status": cache_status,
        "api_usage_mode": access["usage_mode"],
        "attribution": access["attribution"],
        "data_license": access["data_license"],
        "publication_delay_days": REANALYSIS_PUBLICATION_DELAY_DAYS,
        "provider_billing_call_equivalent_estimate": round(
            interval_days / 14.0 * len(DAILY_VARIABLES) / 10.0, 3
        ),
        "recency_status": recency_status,
        "provider_units": EXPECTED_UNITS,
        "units": NORMALIZED_UNITS,
        "records": records,
        "missing_dates": missing_dates,
        "missing_variables": sorted(missing_variables),
        "raw_precipitation_is_effective_rainfall": False,
        "et0_cross_check_semantics": (
            "FAO56 recomputation from daily ERA5-Seamless aggregates is a diagnostic "
            "comparison, not independent validation or field measurement."
        ),
        "operational_recommendation_allowed": False,
    }
    if cache_status == "NETWORK":
        try:
            store_response(cache_store, cache_key, payload, retrieved_at_utc)
        except (OSError, sqlite3.Error, TypeError, ValueError):
            pass
    return result
