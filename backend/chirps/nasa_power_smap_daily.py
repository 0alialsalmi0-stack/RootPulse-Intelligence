"""NASA POWER daily high-resolution SMAP L4 soil-moisture alias adapter.

NASA POWER exposes SMAP L4 surface/root-zone volumetric moisture on a daily
UTC grid (~0.09 degree delivery grid, sourced from native ~9 km EASE-Grid).
This public API path does not require Earthdata credentials. It is separate
from the direct 3-hourly NSIDC HDF5 connector and must not be silently merged
with it because spatial/temporal aggregation differs.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import requests

from provider_resilience import request_with_retries
NASA_POWER_DAILY_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMETERS = ("SFMC", "RZMC", "PRMC")
EXPECTED_UNITS = {
    "SFMC": "m³/m³",
    "RZMC": "m³/m³",
    "PRMC": "m³/m³",
}
UNIT_ALIASES = {"m^3/m^3", "m3/m3", "m³/m³"}
SMAP_START_DATE = date(2015, 3, 31)


class NasaPowerSmapError(RuntimeError):
    """NASA POWER SMAP alias request or validation error."""


def _coordinate(value, label, low, high):
    if isinstance(value, bool):
        raise NasaPowerSmapError(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise NasaPowerSmapError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise NasaPowerSmapError(f"{label} is outside its valid range.")
    return number


def fetch_nasa_power_smap_daily(
    latitude,
    longitude,
    start_date: date,
    end_date: date,
    *,
    session=None,
):
    """Retrieve daily SMAP-derived surface/root-zone volumetric moisture."""
    latitude = _coordinate(latitude, "latitude", -84.66, 84.66)
    longitude = _coordinate(longitude, "longitude", -180, 180)
    if (
        not isinstance(start_date, date) or isinstance(start_date, datetime)
        or not isinstance(end_date, date) or isinstance(end_date, datetime)
        or end_date < start_date
    ):
        raise NasaPowerSmapError("start_date/end_date must be ordered calendar dates.")
    if start_date < SMAP_START_DATE:
        raise NasaPowerSmapError("NASA POWER SMAP data begin on 2015-03-31.")
    if (end_date - start_date).days > 30:
        raise NasaPowerSmapError("NASA POWER SMAP request window cannot exceed 31 days.")
    params = {
        "parameters": ",".join(PARAMETERS),
        "community": "HY",
        "longitude": longitude,
        "latitude": latitude,
        "start": start_date.strftime("%Y%m%d"),
        "end": end_date.strftime("%Y%m%d"),
        "format": "JSON",
        "time-standard": "UTC",
    }
    http = session or requests.Session()
    try:
        response = request_with_retries(
            http, "GET", NASA_POWER_DAILY_URL,
            params=params,
            timeout=(15, 60),
            headers={"Accept": "application/json", "User-Agent": "RootPulse-Intelligence/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        detail = getattr(response, "text", "") if response is not None else ""
        detail = str(detail).replace("\\n", " ")[:600]
        raise NasaPowerSmapError(
            f"NASA POWER SMAP request failed ({type(exc).__name__}, HTTP {status}): {detail}"
        ) from exc
    if not isinstance(payload, dict):
        raise NasaPowerSmapError("NASA POWER SMAP response is not a JSON object.")
    properties = payload.get("properties")
    parameter_data = properties.get("parameter") if isinstance(properties, dict) else None
    if not isinstance(parameter_data, dict):
        raise NasaPowerSmapError("NASA POWER response has no SMAP parameter data.")
    header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    returned_units = header.get("parameter")
    if not isinstance(returned_units, dict):
        returned_units = {}
    units = {}
    for name in PARAMETERS:
        unit = returned_units.get(name)
        if unit is not None and (
            not isinstance(unit, str) or unit.strip().lower() not in UNIT_ALIASES
        ):
            raise NasaPowerSmapError(f"NASA POWER {name} unit is unexpected.")
        # NASA POWER's published HY parameter dictionary defines these units;
        # some API responses omit the parameter-unit header entirely.
        units[name] = unit if isinstance(unit, str) else EXPECTED_UNITS[name]
        if not isinstance(parameter_data.get(name), dict):
            raise NasaPowerSmapError(f"NASA POWER omitted the {name} daily series.")
    expected_dates = [
        (start_date + timedelta(days=index)).strftime("%Y%m%d")
        for index in range((end_date - start_date).days + 1)
    ]
    records = []
    missing_sentinels = {-999.0, -9999.0, -999.9}
    for day in expected_dates:
        record = {"date": f"{day[:4]}-{day[4:6]}-{day[6:8]}", "record_status": "COMPLETE"}
        for name in PARAMETERS:
            raw = parameter_data[name].get(day)
            if raw is None:
                value = None
            else:
                if isinstance(raw, bool):
                    raise NasaPowerSmapError(f"NASA POWER {name} value is boolean.")
                try:
                    value = float(raw)
                except (TypeError, ValueError) as exc:
                    raise NasaPowerSmapError(f"NASA POWER {name} value is not numeric.") from exc
                if not math.isfinite(value):
                    raise NasaPowerSmapError(f"NASA POWER {name} value is not finite.")
                if value in missing_sentinels:
                    value = None
                elif not 0 <= value <= 1:
                    raise NasaPowerSmapError(f"NASA POWER {name} volumetric moisture is outside 0–1.")
            record[name] = value
            if value is None:
                record["record_status"] = "PARTIAL"
        records.append(record)
    if [item["date"] for item in records] != [
        (start_date + timedelta(days=index)).isoformat()
        for index in range(len(expected_dates))
    ]:
        raise NasaPowerSmapError("NASA POWER SMAP daily sequence is incomplete.")
    if any(record["RZMC"] is None or record["SFMC"] is None for record in records):
        # Keep valid partial records visible, but do not claim a complete series.
        status = "PARTIAL"
    else:
        status = "AVAILABLE"
    geometry = payload.get("geometry")
    coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
    returned_lon = coords[0] if isinstance(coords, list) and len(coords) >= 2 else None
    returned_lat = coords[1] if isinstance(coords, list) and len(coords) >= 2 else None
    return {
        "source_id": "nasa_power_smap_l4_daily",
        "provider": "NASA POWER (SMAP L4 high-resolution pathway)",
        "dataset": "SMAP L4 daily UTC surface/root-zone soil moisture",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "SMAP_L4_ASSIMILATED_SOIL_MOISTURE_DAILY_REGRIDDED_NOT_FIELD_OBSERVATION",
        "dataset_source": "NASA SMAP L4 Catchment land-surface model constrained by SMAP L-band brightness temperatures",
        "native_source_grid": "EASE-Grid 2.0, approximately 9 km",
        "delivery_grid": "NASA POWER approximately 0.09 degree latitude/longitude",
        "nominal_native_spatial_resolution_m": 9000,
        "temporal_resolution": "daily UTC",
        "surface_depth": "0-5 cm vertical average",
        "root_zone_depth": "0-100 cm vertical average",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "returned_latitude": returned_lat,
        "returned_longitude": returned_lon,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "time_standard": "UTC",
        "units": units,
        "unit_metadata_source": "NASA POWER Hydrology methodology parameter table when response header omits units",
        "units_returned_by_api": bool(returned_units),
        "records": records,
        "status": status,
        "credentials_required": False,
        "direct_nsidc_3hourly_connector_is_separate": True,
        "do_not_merge_with_direct_nsidc_series": True,
        "operational_recommendation_allowed": False,
        "limitations": [
            "Daily values are temporal aggregates and cannot replace the direct 3-hourly NSIDC product.",
            "POWER regrids native SMAP L4 data to an approximately 0.09-degree latitude/longitude delivery grid.",
            "Root-zone values represent the top 0-100 cm model layer, not a local in-situ measurement.",
                "Grid cells are not farm polygon averages.",
        ],
    }
