"""Validated Open-Meteo forecast adapter with bounded SQLite caching.

Provider ET0 and precipitation are forecast estimates. Stale cache results are
explicitly marked and must not be used for operational irrigation decisions.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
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
HOURLY_CLIMATE_VARIABLES = ("relative_humidity_2m", "wind_speed_10m")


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


def _aggregate_hourly_climate_inputs(
    payload: dict,
    daily_dates: list[str],
) -> dict[str, dict]:
    """Aggregate complete local-day hourly RH and wind for FAO-56 Kc adjustment.

    Partial days (usually the current forecast day), missing hourly values,
    duplicate timestamps, and invalid timezone metadata never become daily
    minimum/mean climate inputs.
    """
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return {
            day: {
                "relative_humidity_2m_min_from_hourly": None,
                "wind_speed_10m_mean_from_hourly": None,
                "climate_input_status": "HOURLY_DATA_UNAVAILABLE",
                "climate_hourly_sample_count": 0,
                "climate_hourly_expected_count": None,
            }
            for day in daily_dates
        }

    units = payload.get("hourly_units") or {}
    expected_units = {"relative_humidity_2m": "%", "wind_speed_10m": "m/s"}
    for variable, expected in expected_units.items():
        if units.get(variable) != expected:
            raise WeatherForecastError(
                f"Unsupported or missing hourly unit for {variable}: {units.get(variable)!r}"
            )

    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise WeatherForecastError("Hourly forecast contains no timestamps.")
    arrays = {}
    for variable in HOURLY_CLIMATE_VARIABLES:
        values = hourly.get(variable)
        if not isinstance(values, list) or len(values) != len(times):
            raise WeatherForecastError(
                f"Hourly forecast array {variable} is missing or has inconsistent length."
            )
        arrays[variable] = values

    timezone_name = payload.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name:
        raise WeatherForecastError("Forecast timezone is required for daily hourly aggregation.")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise WeatherForecastError("Forecast timezone must be a valid IANA timezone.") from exc

    grouped = {day: [] for day in daily_dates}
    seen = set()
    previous = None
    timestamp_mode = None
    for index, raw_time in enumerate(times):
        if not isinstance(raw_time, str):
            raise WeatherForecastError("Hourly forecast timestamps must be strings.")
        try:
            raw_stamp = datetime.fromisoformat(raw_time)
        except ValueError as exc:
            raise WeatherForecastError(f"Invalid hourly forecast timestamp: {raw_time!r}") from exc
        current_mode = "OFFSET_AWARE" if raw_stamp.tzinfo is not None else "LOCAL_NAIVE"
        if timestamp_mode is not None and current_mode != timestamp_mode:
            raise WeatherForecastError("Hourly timestamps mix offset-aware and local-naive formats.")
        timestamp_mode = current_mode
        if raw_stamp.tzinfo is not None:
            order_key = raw_stamp.astimezone(timezone.utc)
            local_stamp = raw_stamp.astimezone(zone).replace(tzinfo=None)
            unique_key = order_key.isoformat(timespec="minutes")
        else:
            order_key = raw_stamp
            local_stamp = raw_stamp
            unique_key = local_stamp.isoformat(timespec="minutes")
        if previous is not None and order_key <= previous:
            raise WeatherForecastError("Hourly forecast timestamps must be unique and ordered.")
        previous = order_key
        if unique_key in seen:
            raise WeatherForecastError("Hourly forecast contains duplicate timestamps.")
        seen.add(unique_key)
        day = local_stamp.date().isoformat()
        if day not in grouped:
            continue
        humidity = _finite_number(
            arrays["relative_humidity_2m"][index],
            "hourly relative_humidity_2m",
            0,
            100,
        )
        wind = _finite_number(
            arrays["wind_speed_10m"][index],
            "hourly wind_speed_10m",
            0,
            100,
        )
        grouped[day].append((local_stamp, humidity, wind))

    result = {}
    for day in daily_dates:
        local_day = date.fromisoformat(day)
        start = datetime.combine(local_day, time.min, tzinfo=zone)
        end = datetime.combine(local_day + timedelta(days=1), time.min, tzinfo=zone)
        expected = int(
            (end.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds()
            / 3600
        )
        samples = grouped[day]
        complete = (
            len(samples) == expected
            and expected in (23, 24, 25)
            and all(humidity is not None and wind is not None for _, humidity, wind in samples)
        )
        result[day] = {
            "relative_humidity_2m_min_from_hourly": (
                min(humidity for _, humidity, _ in samples) if complete else None
            ),
            "wind_speed_10m_mean_from_hourly": (
                sum(wind for _, _, wind in samples) / len(samples) if complete else None
            ),
            "climate_input_status": (
                "COMPLETE_LOCAL_DAY_HOURLY_AGGREGATE"
                if complete else "INCOMPLETE_HOURLY_COVERAGE"
            ),
            "climate_hourly_sample_count": len(samples),
            "climate_hourly_expected_count": expected,
        }
    return result


def _normalize_payload(payload: dict, latitude: float, longitude: float, now: datetime):
    if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
        raise WeatherForecastError("Open-Meteo response has no daily object.")
    daily = payload["daily"]
    units = payload.get("daily_units") or {}
    provider_expected_units = {
        "et0_fao_evapotranspiration": "mm",
        "precipitation_sum": "mm",
        "temperature_2m_max": "°C",
        "temperature_2m_min": "°C",
        "relative_humidity_2m_mean": "%",
        "wind_speed_10m_max": "m/s",
        "shortwave_radiation_sum": "MJ/m²",
    }
    for variable, expected in provider_expected_units.items():
        if units.get(variable) != expected:
            raise WeatherForecastError(
                f"Unsupported or missing unit for {variable}: {units.get(variable)!r}"
            )
    normalized_units = {
        **provider_expected_units,
        "relative_humidity_2m_min_from_hourly": "%",
        "wind_speed_10m_mean_from_hourly": "m/s",
    }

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

    if len(set(dates)) != len(dates):
        raise WeatherForecastError("Forecast daily dates must be unique.")
    if dates != sorted(dates):
        raise WeatherForecastError("Forecast daily dates must be ordered.")
    for day in dates:
        if not isinstance(day, str):
            raise WeatherForecastError("Forecast date must be a string.")
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError as exc:
            raise WeatherForecastError(f"Invalid forecast date: {day!r}") from exc
    hourly_climate = _aggregate_hourly_climate_inputs(payload, dates)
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
        record.update(hourly_climate[day])
        if record["relative_humidity_2m_min_from_hourly"] is None:
            missing.add("relative_humidity_2m_min_from_hourly")
        if record["wind_speed_10m_mean_from_hourly"] is None:
            missing.add("wind_speed_10m_mean_from_hourly")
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
        "units": normalized_units,
        "records": records,
        "hourly_climate_aggregation": {
            "source_id": "open_meteo_forecast_hourly",
            "method": "LOCAL_DAY_MIN_RH_AND_ARITHMETIC_MEAN_10M_WIND",
            "timezone": payload.get("timezone"),
            "wind_10m_to_2m_conversion_deferred_to_fao56_eq47": True,
            "partial_days_are_excluded": True,
        },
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
                "hourly": ",".join(HOURLY_CLIMATE_VARIABLES),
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
    key = f"open-meteo:v2-hourly-climate:{access['usage_mode']}:{latitude:.5f}:{longitude:.5f}:{days}"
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
