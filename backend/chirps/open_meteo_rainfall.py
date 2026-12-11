"""Independent rainfall comparison using Open-Meteo archive.

This adapter never labels raw precipitation as CHIRPS or effective rainfall.
Access mode is explicitly selected to respect the provider's licence terms.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import requests

from open_meteo_access import OpenMeteoAccessError, resolve_open_meteo_access


class OpenMeteoError(RuntimeError):
    pass


def fetch_daily_rainfall(
    longitude: float,
    latitude: float,
    start_date: date,
    end_date: date,
    session=None,
):
    if (
        isinstance(longitude, bool)
        or isinstance(latitude, bool)
        or not math.isfinite(float(longitude))
        or not math.isfinite(float(latitude))
        or not -180 <= float(longitude) <= 180
        or not -90 <= float(latitude) <= 90
    ):
        raise ValueError("Invalid WGS84 coordinates.")

    if end_date < start_date:
        raise ValueError("Invalid date range.")
    if (end_date - start_date).days + 1 > 31:
        raise ValueError("Open-Meteo rainfall interval must not exceed 31 days.")

    try:
        access = resolve_open_meteo_access("archive")
    except OpenMeteoAccessError as exc:
        raise OpenMeteoError(str(exc)) from exc

    client = session or requests.Session()
    params = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "daily": "precipitation_sum",
        "timezone": "UTC",
        "precipitation_unit": "mm",
        "models": "era5",
    }
    params.update(access["params"])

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
        raise OpenMeteoError(
            f"Open-Meteo archive request failed ({type(exc).__name__})."
        ) from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
        raise OpenMeteoError("Open-Meteo response has no daily object.")

    daily = payload["daily"]
    dates = daily.get("time")
    values = daily.get("precipitation_sum")
    units = payload.get("daily_units") or {}
    if units.get("precipitation_sum") != "mm":
        raise OpenMeteoError(
            f"Unsupported or missing precipitation unit: {units.get('precipitation_sum')!r}"
        )
    if (
        not isinstance(dates, list)
        or not isinstance(values, list)
        or len(dates) != len(values)
    ):
        raise OpenMeteoError("Open-Meteo response has inconsistent daily arrays.")

    records = []
    for day_text, raw_value in zip(dates, values):
        try:
            day = date.fromisoformat(day_text)
        except (TypeError, ValueError) as exc:
            raise OpenMeteoError(
                f"Invalid Open-Meteo date: {day_text!r}"
            ) from exc
        if day < start_date or day > end_date:
            raise OpenMeteoError("Open-Meteo returned a date outside the requested interval.")

        if raw_value is None:
            number = None
        else:
            if isinstance(raw_value, bool):
                raise OpenMeteoError("Precipitation must be numeric, not boolean.")
            try:
                number = float(raw_value)
            except (TypeError, ValueError) as exc:
                raise OpenMeteoError(
                    f"Invalid precipitation value: {raw_value!r}"
                ) from exc
            if not math.isfinite(number) or number < 0:
                raise OpenMeteoError(f"Invalid precipitation value: {number}")

        records.append({
            "date": day.isoformat(),
            "precipitation_mm": number,
            "unit": "mm/day",
            "is_missing": number is None,
        })

    expected = [
        start_date + timedelta(days=index)
        for index in range((end_date - start_date).days + 1)
    ]
    by_date = {record["date"]: record for record in records}
    if len(by_date) != len(records):
        raise OpenMeteoError("Open-Meteo returned duplicate daily dates.")
    missing = [
        day.isoformat() for day in expected
        if day.isoformat() not in by_date
    ]
    if missing:
        raise OpenMeteoError(
            "Open-Meteo omitted requested dates: " + ", ".join(missing)
        )

    return {
        "provider": "Open-Meteo",
        "dataset": "Historical Weather API precipitation_sum",
        "model": "ERA5; pinned model",
        "dataset_version": None,
        "longitude": payload.get("longitude", longitude),
        "latitude": payload.get("latitude", latitude),
        "timezone": payload.get("timezone", "UTC"),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "records": [by_date[day.isoformat()] for day in expected],
        "api_usage_mode": access["usage_mode"],
        "attribution": access["attribution"],
        "data_license": access["data_license"],
        "provenance_note": (
            "Independent gridded weather reanalysis/model data. "
            "This is not CHIRPS and must never be labelled "
            "or merged as CHIRPS. Raw precipitation is not effective rainfall."
        ),
    }
