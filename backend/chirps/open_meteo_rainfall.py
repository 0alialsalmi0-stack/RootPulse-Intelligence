
"""Independent rainfall comparison using Open-Meteo archive."""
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
    session=None
):
    if not (
        -180 <= longitude <= 180
        and -90 <= latitude <= 90
    ):
        raise ValueError("Invalid WGS84 coordinates.")

    if end_date < start_date:
        raise ValueError("Invalid date range.")

    client = session or requests.Session()

    try:
        response = client.get(
            "https://archive-api.open-meteo.com/v1/archive",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "daily": "precipitation_sum",
                "timezone": "UTC",
                "precipitation_unit": "mm"
            }
    params.update(access["params"])
    try:
        response = client.get(
            access["url"],
            params=params,
            timeout=(15, 45),
            headers={
                "Accept": "application/json",
                "User-Agent": "RootPulse-Intelligence/1.0"
            }
        )

        response.raise_for_status()
        payload = response.json()

    except (requests.RequestException, ValueError) as exc:
        raise OpenMeteoError(
            f"Open-Meteo archive request failed: {exc}"
        ) from exc

    daily = payload.get("daily", {})
    dates = daily.get("time")
    values = daily.get("precipitation_sum")

    if (
        not isinstance(dates, list)
        or not isinstance(values, list)
        or len(dates) != len(values)
    ):
        raise OpenMeteoError(
            "Open-Meteo response has inconsistent daily arrays."
        )

    records = []

    for day_text, raw_value in zip(dates, values):
        try:
            day = date.fromisoformat(day_text)
        except (TypeError, ValueError) as exc:
            raise OpenMeteoError(
                f"Invalid Open-Meteo date: {day_text!r}"
            ) from exc

        if raw_value is None:
            number = None
        else:
            try:
                number = float(raw_value)
            except (TypeError, ValueError) as exc:
                raise OpenMeteoError(
                    f"Invalid precipitation value: {raw_value!r}"
                ) from exc

            if not math.isfinite(number) or number < 0:
                raise OpenMeteoError(
                    f"Invalid precipitation value: {number}"
                )

        records.append({
            "date": day.isoformat(),
            "precipitation_mm": number,
            "unit": "mm/day",
            "is_missing": number is None
        })

    expected = [
        start_date + timedelta(days=i)
        for i in range(
            (end_date - start_date).days + 1
        )
    ]

    by_date = {
        record["date"]: record
        for record in records
    }

    missing = [
        day.isoformat()
        for day in expected
        if day.isoformat() not in by_date
    ]

    if missing:
        raise OpenMeteoError(
            "Open-Meteo omitted requested dates: "
            + ", ".join(missing)
        )

    return {
        "provider": "Open-Meteo",
        "dataset": "Historical Weather API precipitation_sum",
        "model": "Best Match; exact model not pinned",
        "dataset_version": None,
        "longitude": payload.get("longitude", longitude),
        "latitude": payload.get("latitude", latitude),
        "timezone": payload.get("timezone", "UTC"),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "records": [
            by_date[day.isoformat()]
            for day in expected
        ],
        "api_usage_mode": access["usage_mode"],
        "attribution": access["attribution"],
        "provenance_note": (
            "Independent gridded weather reanalysis/model data. "
            "This is not CHIRPS and must never be labelled "
            "or merged as CHIRPS."
        )
    }
