"""Validated Open-Meteo forecast adapter with bounded SQLite caching.

Provider ET0 and precipitation are forecast estimates. Stale cache results are
explicitly marked and must not be used for operational irrigation decisions.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from open_meteo_access import OpenMeteoAccessError, resolve_open_meteo_access


FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 3 * 60 * 60
MAX_STALE_SECONDS = 24 * 60 * 60
VARIABLES = (
    "et0_fao_evapotranspiration",
    "precipitation_sum",
    "temperature_2m_max",
    "temperature_2m_min",
    "relative_humidity_2m_mean",
    "wind_speed_10m_max",
    "shortwave_radiation_sum",
)


class WeatherForecastError(RuntimeError):
    """Raised when forecast data cannot be validated or retrieved."""


class SQLiteForecastCache:
    def __init__(self, path: str | None = None):
        self.path = path or os.getenv(
            "ROOTPULSE_WEATHER_CACHE_DB",
            "/tmp/rootpulse_weather_cache.sqlite3",
        )
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS weather_forecast_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL
                )"""
            )

    def get(self, key: str):
        with sqlite3.connect(self.path) as connection:
            row = connection.execute(
                "SELECT payload_json, retrieved_at_utc "
                "FROM weather_forecast_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        try:
            return {
                "payload": json.loads(row[0]),
                "retrieved_at_utc": row[1],
            }
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    def put(self, key: str, payload: dict, retrieved_at_utc: str):
        encoded = json.dumps(payload, allow_nan=False, separators=(",", ":"))
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """INSERT INTO weather_forecast_cache
                   (cache_key, payload_json, retrieved_at_utc)
                   VALUES (?, ?, ?)
                   ON CONFLICT(cache_key) DO UPDATE SET
                   payload_json=excluded.payload_json,
                   retrieved_at_utc=excluded.retrieved_at_utc""",
                (key, encoded, retrieved_at_utc),
            )


def _finite_number(value, name, minimum=None, maximum=None):
    if value is None:
        return None
    if isinstance(value, bool):
        raise WeatherForecastError(f"{name} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise WeatherForecastError(f"{name} is not numeric.") from exc
    if not math.isfinite(number):
        raise WeatherForecastError(f"{name} is not finite.")
    if minimum is not None and number < minimum:
        raise WeatherForecastError(f"{name} is below its valid range.")
    if maximum is not None and number > maximum:
        raise WeatherForecastError(f"{name} is above its valid range.")
    return number


def _validate_coordinates(latitude: float, longitude: float):
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValueError("Coordinates must be numeric, not boolean.")
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError) as exc:
        raise ValueError("Coordinates must be numeric.") from exc
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("Latitude must be finite and within [-90, 90].")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise ValueError("Longitude must be finite and within [-180, 180].")
    return latitude, longitude


def _normalize_payload(payload: dict, latitude: float, longitude: float, now: datetime):
    if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
        raise WeatherForecastError("Open-Meteo response has no daily object.")
    daily = payload["daily"]
    units = payload.get("daily_units") or {}
    expected_units = {
        "et0_fao_evapotranspiration": "mm",
        "precipitation_sum": "mm",
        "temperature_2m_max": "°C",
        "temperature_2m_min": "°C",
        "relative_humidity_2m_mean": "%",
        "wind_speed_10m_max": "m/s",
        "shortwave_radiation_sum": "MJ/m²",
    }
    for variable, expected in expected_units.items():
        if units.get(variable) != expected:
            raise WeatherForecastError(
                f"Unsupported or missing unit for {variable}: {units.get(variable)!r}"
            )

    dates = daily.get("time")
    if not isinstance(dates, list) or not dates:
        raise WeatherForecastError("Forecast contains no daily dates.")
    arrays = {}
    for variable in VARIABLES:
        values = daily.get(variable)
        if not isinstance(values, list) or len(values) != len(dates):
            raise WeatherForecastError(
                f"Forecast array {variable} is missing or has inconsistent length."
            )
        arrays[variable] = values

    records = []
    missing = set()
    for index, day in enumerate(dates):
        if not isinstance(day, str):
            raise WeatherForecastError("Forecast date must be a string.")
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError as exc:
            raise WeatherForecastError(f"Invalid forecast date: {day!r}") from exc

        bounds = {
            "et0_fao_evapotranspiration": (0, 25),
            "precipitation_sum": (0, 1000),
            "temperature_2m_max": (-60, 65),
            "temperature_2m_min": (-70, 60),
            "relative_humidity_2m_mean": (0, 100),
            "wind_speed_10m_max": (0, 100),
            "shortwave_radiation_sum": (0, 60),
        }
        record = {"date": day}
        for variable, (minimum, maximum) in bounds.items():
            value = _finite_number(
                arrays[variable][index],
                variable,
                minimum,
                maximum,
            )
            record[variable] = value
            if value is None:
                missing.add(variable)
        if (
            record["temperature_2m_min"] is not None
            and record["temperature_2m_max"] is not None
            and record["temperature_2m_min"] > record["temperature_2m_max"]
        ):
            raise WeatherForecastError("Daily minimum temperature exceeds maximum.")
        records.append(record)

    return {
        "source_id": "open_meteo_forecast",
        "provider": "Open-Meteo",
        "latitude": _finite_number(payload.get("latitude"), "returned latitude", -90, 90),
        "longitude": _finite_number(payload.get("longitude"), "returned longitude", -180, 180),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "timezone": payload.get("timezone"),
        "retrieved_at_utc": now.isoformat(),
        "units": expected_units,
        "records": records,
        "missing_variables": sorted(missing),
        "et0_quality": "ESTIMATED",
        "precipitation_quality": "ESTIMATED",
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }


def _fetch(latitude: float, longitude: float, days: int, session=None, now=None, access=None):
    http = session or requests.Session()
    access = access or resolve_open_meteo_access("forecast")
    params = {
                "latitude": latitude,
                "longitude": longitude,
                "daily": ",".join(VARIABLES),
                "forecast_days": days,
                "timezone": "auto",
                "wind_speed_unit": "ms",
            }
    params.update(access["params"])
    try:
        response = http.get(
            access["url"],
            params=params,
            timeout=(10, 30),
            headers={
                "Accept": "application/json",
                "User-Agent": "RootPulse-Intelligence/1.0",
            },
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise WeatherForecastError(
            f"Open-Meteo forecast request failed ({type(exc).__name__})."
        ) from exc
    result = _normalize_payload(payload, latitude, longitude, now or datetime.now(timezone.utc))
    result["api_usage_mode"] = access["usage_mode"]
    result["attribution"] = access["attribution"]
    result["data_license"] = access["data_license"]
    return result


def get_forecast(
    latitude: float,
    longitude: float,
    days: int = 7,
    cache: SQLiteForecastCache | None = None,
    session=None,
    now: datetime | None = None,
):
    latitude, longitude = _validate_coordinates(latitude, longitude)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 7:
        raise ValueError("forecast_days must be an integer from 1 to 7.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")

    try:
        access = resolve_open_meteo_access("forecast")
    except OpenMeteoAccessError as exc:
        raise WeatherForecastError(str(exc)) from exc

    cache = cache or SQLiteForecastCache()
    key = f"open-meteo:{access['usage_mode']}:{latitude:.5f}:{longitude:.5f}:{days}"
    cached = cache.get(key)
    cached_time = None
    if cached:
        try:
            cached_time = datetime.fromisoformat(cached["retrieved_at_utc"])
            if cached_time.tzinfo is None:
                cached_time = cached_time.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            cached_time = None

    if cached and cached_time:
        age = max(0.0, (now - cached_time).total_seconds())
        if age <= CACHE_TTL_SECONDS:
            result = dict(cached["payload"])
            result["cache_status"] = "FRESH_CACHE"
            result["cache_age_seconds"] = int(age)
            result["freshness"] = "FRESH"
            result["operational_recommendation_allowed"] = False
            return result

    try:
        result = _fetch(latitude, longitude, days, session=session, now=now, access=access)
        cache.put(key, result, now.isoformat())
        result["cache_status"] = "NETWORK"
        result["cache_age_seconds"] = 0
        result["freshness"] = "FRESH"
        return result
    except WeatherForecastError:
        if cached and cached_time:
            age = max(0.0, (now - cached_time).total_seconds())
            if age <= MAX_STALE_SECONDS:
                result = dict(cached["payload"])
                result["cache_status"] = "STALE_CACHE"
                result["cache_age_seconds"] = int(age)
                result["freshness"] = "STALE"
                result["operational_recommendation_allowed"] = False
                result["stale_warning"] = (
                    "Provider unavailable; cached forecast is stale and "
                    "must not be used for operational irrigation advice."
                )
                return result
        raise
