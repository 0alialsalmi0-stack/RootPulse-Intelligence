"""NASA POWER daily point meteorology adapter.

POWER is collected as a separate gridded meteorological evidence stream. It is
not silently substituted for forecast, ERA5, CHIRPS, ET0, effective rainfall,
or field observations.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import requests

from provider_resilience import request_with_retries
NASA_POWER_DAILY_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMETERS = (
    "PRECTOTCORR",
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "RH2M",
    "WS10M",
    "ALLSKY_SFC_SW_DWN",
)
MISSING_SENTINELS = {-999.0, -9999.0, -999.9}
DOCUMENTED_UNITS = {
    "PRECTOTCORR": "mm/day",
    "T2M": "C",
    "T2M_MAX": "C",
    "T2M_MIN": "C",
    "RH2M": "%",
    "WS10M": "m/s",
    "ALLSKY_SFC_SW_DWN": "kW-hr/m^2/day",
}


class NasaPowerError(RuntimeError):
    """Raised when NASA POWER data cannot be retrieved or validated."""


def _coordinate(value, label, minimum, maximum):
    if isinstance(value, bool):
        raise NasaPowerError(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise NasaPowerError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise NasaPowerError(f"{label} is outside its valid range.")
    return number


def _value(raw, parameter):
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise NasaPowerError(f"{parameter} contains a boolean value.")
    try:
        number = float(raw)
    except (TypeError, ValueError) as exc:
        raise NasaPowerError(f"{parameter} contains a non-numeric value.") from exc
    if not math.isfinite(number):
        raise NasaPowerError(f"{parameter} contains a non-finite value.")
    if number in MISSING_SENTINELS:
        return None
    bounds = {
        "PRECTOTCORR": (0.0, 1000.0),
        "T2M": (-90.0, 70.0),
        "T2M_MAX": (-90.0, 75.0),
        "T2M_MIN": (-95.0, 70.0),
        "RH2M": (0.0, 100.0),
        "WS10M": (0.0, 150.0),
        "ALLSKY_SFC_SW_DWN": (0.0, 60.0),
    }
    minimum, maximum = bounds[parameter]
    if not minimum <= number <= maximum:
        raise NasaPowerError(f"{parameter} is outside its physical screening range.")
    return number


def fetch_nasa_power_daily(
    latitude,
    longitude,
    start_date: date,
    end_date: date,
    *,
    session=None,
):
    """Fetch NASA POWER daily UTC point data with native units and provenance."""
    latitude = _coordinate(latitude, "latitude", -90.0, 90.0)
    longitude = _coordinate(longitude, "longitude", -180.0, 180.0)
    if not isinstance(start_date, date) or isinstance(start_date, datetime):
        raise NasaPowerError("start_date must be a date.")
    if not isinstance(end_date, date) or isinstance(end_date, datetime) or end_date < start_date:
        raise NasaPowerError("end_date must be a date on or after start_date.")
    if (end_date - start_date).days > 365:
        raise NasaPowerError("NASA POWER request window cannot exceed 366 days.")

    params = {
        "parameters": ",".join(PARAMETERS),
        "community": "AG",
        "longitude": longitude,
        "latitude": latitude,
        "start": start_date.strftime("%Y%m%d"),
        "end": end_date.strftime("%Y%m%d"),
        "format": "JSON",
        "time-standard": "UTC",
    }
    client = session or requests.Session()
    try:
        response = request_with_retries(
            client, "GET", NASA_POWER_DAILY_URL,
            params=params,
            timeout=(15, 60),
            headers={"Accept": "application/json", "User-Agent": "RootPulse-Intelligence/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise NasaPowerError(f"NASA POWER daily request failed ({type(exc).__name__}).") from exc

    if not isinstance(payload, dict):
        raise NasaPowerError("NASA POWER response must be a JSON object.")
    properties = payload.get("properties")
    parameter_data = properties.get("parameter") if isinstance(properties, dict) else None
    if not isinstance(parameter_data, dict):
        raise NasaPowerError("NASA POWER response has no parameter data.")
    header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    returned_units = header.get("parameter", {})
    if not isinstance(returned_units, dict):
        returned_units = {}
    parameter_units = {}
    for parameter in PARAMETERS:
        unit = returned_units.get(parameter)
        if unit is not None and not isinstance(unit, str):
            raise NasaPowerError(f"{parameter} unit metadata is malformed.")
        parameter_units[parameter] = unit or DOCUMENTED_UNITS[parameter]

    expected_dates = [
        (start_date + timedelta(days=index)).strftime("%Y%m%d")
        for index in range((end_date - start_date).days + 1)
    ]
    records = []
    for day in expected_dates:
        record = {"date": f"{day[:4]}-{day[4:6]}-{day[6:8]}", "record_status": "COMPLETE"}
        for parameter in PARAMETERS:
            series = parameter_data.get(parameter)
            if not isinstance(series, dict) or day not in series:
                raise NasaPowerError(f"NASA POWER omitted {parameter} for {day}.")
            record[parameter] = _value(series[day], parameter)
            if record[parameter] is None:
                record["record_status"] = "PARTIAL"
        records.append(record)

    if len(records) != len(expected_dates):
        raise NasaPowerError("NASA POWER returned incomplete daily coverage.")

    return {
        "source_id": "nasa_power_daily",
        "provider": "NASA POWER",
        "dataset": "Daily Point API",
        "dataset_version": header.get("api_version"),
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "NASA_POWER_GRIDDED_METEOROLOGY_NOT_FIELD_OBSERVATION",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "returned_latitude": payload.get("geometry", {}).get("coordinates", [None, None])[1]
            if isinstance(payload.get("geometry"), dict) else None,
        "returned_longitude": payload.get("geometry", {}).get("coordinates", [None, None])[0]
            if isinstance(payload.get("geometry"), dict) else None,
        "time_standard": "UTC",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "units": parameter_units,
        "unit_metadata_source": "NASA POWER Daily API parameter dictionary when response header omits units",
        "units_returned_by_api": bool(returned_units),
        "parameters": list(PARAMETERS),
        "records": records,
        "missing_value_policy": "NASA POWER missing sentinels are represented as null; no zero filling.",
        "raw_precipitation_is_effective_rainfall": False,
        "et0_provided": False,
        "operational_recommendation_allowed": False,
    }
