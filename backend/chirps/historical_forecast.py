"""Pinned ECMWF IFS historical forecast archive adapter.

This archive stitches the initial hours of successive forecast runs into a
continuous series. It is model output, not ground truth and not a fixed-lead
forecast verification dataset.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, timedelta, timezone

import requests

from historical_weather import (
    BOUNDS,
    DAILY_VARIABLES,
    EXPECTED_UNITS,
    NORMALIZED_UNITS,
)
from open_meteo_access import OpenMeteoAccessError, resolve_open_meteo_access
from open_meteo_response_cache import (
    build_response_cache_key,
    get_fresh_response,
    store_response,
)
from weather_forecast import SQLiteForecastCache


HISTORICAL_FORECAST_START = date(2022, 11, 7)
MODEL_ID = "ecmwf_ifs"
MAX_INTERVAL_DAYS = 31
HISTORICAL_FORECAST_CACHE_TTL_SECONDS = 6 * 60 * 60


class HistoricalForecastError(RuntimeError):
    """Raised when the historical forecast archive cannot be retrieved or validated."""


def _finite(value, label, minimum=None, maximum=None):
    if value is None:
        return None
    if isinstance(value, bool):
        raise HistoricalForecastError(f"{label} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalForecastError(f"{label} is not numeric.") from exc
    if not math.isfinite(number):
        raise HistoricalForecastError(f"{label} is not finite.")
    if minimum is not None and number < minimum:
        raise HistoricalForecastError(f"{label} is below its valid range.")
    if maximum is not None and number > maximum:
        raise HistoricalForecastError(f"{label} is above its valid range.")
    return number


def fetch_historical_forecast(
    latitude,
    longitude,
    start_date: date,
    end_date: date,
    *,
    session=None,
    cache=None,
    now: datetime | None = None,
):
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValueError("Coordinates must be numeric.")
    latitude = _finite(latitude, "latitude", -90.0, 90.0)
    longitude = _finite(longitude, "longitude", -180.0, 180.0)
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise ValueError("start_date and end_date must be date values.")
    if start_date < HISTORICAL_FORECAST_START:
        raise ValueError(
            f"ECMWF IFS historical forecast archive starts on {HISTORICAL_FORECAST_START.isoformat()}."
        )
    if end_date < start_date:
        raise ValueError("end_date must not be earlier than start_date.")
    interval_days = (end_date - start_date).days + 1
    if interval_days > MAX_INTERVAL_DAYS:
        raise ValueError(f"Date interval must not exceed {MAX_INTERVAL_DAYS} days.")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    if end_date > now.astimezone(timezone.utc).date():
        raise ValueError("Historical forecast end_date cannot be in the future.")

    try:
        access = resolve_open_meteo_access("historical_forecast")
    except OpenMeteoAccessError as exc:
        raise HistoricalForecastError(str(exc)) from exc

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": "auto",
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
    cache_key = build_response_cache_key("historical_forecast_ifs", access["url"], params)
    cached = get_fresh_response(
        cache_store, cache_key, now, HISTORICAL_FORECAST_CACHE_TTL_SECONDS
    )
    if cached is not None:
        payload, retrieved_at_utc = cached
        cache_status = "FRESH_CACHE"
    else:
        client = session or requests.Session()
        try:
            response = client.get(
                access["url"],
                params=params,
                timeout=(15, 45),
                headers={
                    "Accept": "application/json",
                    "User-Agent": "RootPulse-Intelligence/1.0",
                },
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise HistoricalForecastError(
                f"Open-Meteo historical forecast request failed ({type(exc).__name__})."
            ) from exc
        cache_status = "NETWORK" if cache_store is not None else "DISABLED"
        retrieved_at_utc = now.astimezone(timezone.utc).isoformat()

    if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
        raise HistoricalForecastError("Historical forecast response has no daily object.")
    units = payload.get("daily_units") or {}
    for variable, expected in EXPECTED_UNITS.items():
        if units.get(variable) != expected:
            raise HistoricalForecastError(
                f"Unsupported or missing unit for {variable}: {units.get(variable)!r}"
            )

    daily = payload["daily"]
    dates = daily.get("time")
    if not isinstance(dates, list):
        raise HistoricalForecastError("Historical forecast dates are missing.")
    arrays = {}
    for variable in DAILY_VARIABLES:
        values = daily.get(variable)
        if not isinstance(values, list) or len(values) != len(dates):
            raise HistoricalForecastError(
                f"Historical forecast array {variable} is missing or inconsistent."
            )
        arrays[variable] = values

    returned_latitude = _finite(payload.get("latitude"), "returned latitude", -90, 90)
    returned_longitude = _finite(payload.get("longitude"), "returned longitude", -180, 180)
    timezone_name = payload.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise HistoricalForecastError("Historical forecast timezone is missing.")

    by_date = {}
    for index, day_text in enumerate(dates):
        try:
            day = date.fromisoformat(day_text)
        except (TypeError, ValueError) as exc:
            raise HistoricalForecastError(
                f"Invalid historical forecast date: {day_text!r}"
            ) from exc
        if day < start_date or day > end_date or day.isoformat() in by_date:
            raise HistoricalForecastError(
                "Historical forecast returned an out-of-range or duplicate date."
            )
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
            raise HistoricalForecastError("Daily minimum temperature exceeds maximum.")
        if (
            record["relative_humidity_2m_min"] is not None
            and record["relative_humidity_2m_max"] is not None
            and record["relative_humidity_2m_min"] > record["relative_humidity_2m_max"]
        ):
            raise HistoricalForecastError("Daily minimum relative humidity exceeds maximum.")
        if (
            record["wind_speed_10m_mean"] is not None
            and record["wind_speed_10m_max"] is not None
            and record["wind_speed_10m_mean"] > record["wind_speed_10m_max"] + 1e-6
        ):
            raise HistoricalForecastError("Daily mean wind speed exceeds daily maximum.")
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

    result = {
        "source_id": "open_meteo_ecmwf_ifs_historical_forecast",
        "provider": "Open-Meteo / ECMWF",
        "dataset": "Historical Forecast API",
        "model_id": MODEL_ID,
        "model_name": "ECMWF IFS 0.4 degree",
        "model_available_from": HISTORICAL_FORECAST_START.isoformat(),
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "ARCHIVED_OPERATIONAL_FORECAST_MODEL_OUTPUT",
        "archive_semantics": (
            "Continuous series stitched from the initial hours of successive model runs; "
            "not a fixed-lead forecast verification series."
        ),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "grid_cell_latitude": returned_latitude,
        "grid_cell_longitude": returned_longitude,
        "spatial_resolution_degrees": 0.4,
        "timezone": timezone_name,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "retrieved_at_utc": retrieved_at_utc,
        "cache_status": cache_status,
        "provider_billing_call_equivalent_estimate": round(
            interval_days / 14.0 * len(DAILY_VARIABLES) / 10.0, 3
        ),
        "provider_units": EXPECTED_UNITS,
        "units": NORMALIZED_UNITS,
        "records": records,
        "missing_dates": missing_dates,
        "missing_variables": sorted(missing_variables),
        "api_usage_mode": access["usage_mode"],
        "attribution": access["attribution"],
        "data_license": access["data_license"],
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }
    if cache_status == "NETWORK":
        try:
            store_response(cache_store, cache_key, payload, retrieved_at_utc)
        except (OSError, sqlite3.Error, TypeError, ValueError):
            pass
    return result
