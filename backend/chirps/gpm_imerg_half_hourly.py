"""NASA GPM IMERG V07B Final half-hourly point-sampling adapter.

The V07 half-hourly gauge-adjusted merged field is Grid/precipitation
(mm/hr); in V07 this variable was formerly named precipitationCal.
A 30-minute accumulation is rate_mm_hr * 0.5. Raw precipitation is not
effective rainfall. NASA Earthdata credentials are required for downloads.
"""
from __future__ import annotations

import io
import math
import os
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import h5py
import numpy as np
import requests

from provider_resilience import request_with_retries

CMR_GRANULES_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
VERSION = "07"
RUN_PRODUCTS = {
    "EARLY": {
        "short_name": "GPM_3IMERGHHE",
        "doi": "10.5067/GPM/IMERG/3B-HH-E/07",
        "source_id": "gpm_imerg_early_half_hourly_v07",
        "dataset": "GPM IMERG Early Precipitation L3 Half Hourly 0.1 degree V07",
    },
    "LATE": {
        "short_name": "GPM_3IMERGHHL",
        "doi": "10.5067/GPM/IMERG/3B-HH-L/07",
        "source_id": "gpm_imerg_late_half_hourly_v07",
        "dataset": "GPM IMERG Late Precipitation L3 Half Hourly 0.1 degree V07",
    },
    "FINAL": {
        "short_name": "GPM_3IMERGHH",
        "doi": "10.5067/GPM/IMERG/3B-HH/07",
        "source_id": "gpm_imerg_final_half_hourly_v07",
        "dataset": "GPM IMERG Final Precipitation L3 Half Hourly 0.1 degree V07",
    },
}
EARTHDATA_CLOUD_HOST = "data.gesdisc.earthdata.nasa.gov"
LEGACY_GESDISC_SUFFIX = ".gesdisc.eosdis.nasa.gov"
MAX_DOWNLOAD_BYTES = 32 * 1024 * 1024
HALF_HOUR_SECONDS = 1800
EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)


class GpmImergHalfHourlyError(RuntimeError):
    """IMERG half-hourly discovery, authentication, download or validation error."""


def _coordinate(value, label, low, high):
    if isinstance(value, bool):
        raise GpmImergHalfHourlyError(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise GpmImergHalfHourlyError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise GpmImergHalfHourlyError(f"{label} is outside its valid range.")
    return number


def _decode(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, np.bytes_):
        return bytes(value).decode("utf-8", errors="replace")
    return str(value)


def _read_value(dataset, index):
    raw = dataset[index]
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise GpmImergHalfHourlyError(f"{dataset.name} contains a non-numeric value.") from exc
    if not math.isfinite(value):
        return None
    for key in ("_FillValue", "missing_value", "CodeMissingValue"):
        if key in dataset.attrs:
            try:
                fill = float(np.asarray(dataset.attrs[key]).reshape(-1)[0])
                if value == fill:
                    return None
            except (TypeError, ValueError):
                continue
    scale = float(np.asarray(dataset.attrs.get("scale_factor", 1.0)).reshape(-1)[0])
    offset = float(np.asarray(dataset.attrs.get("add_offset", 0.0)).reshape(-1)[0])
    if not math.isfinite(scale) or not math.isfinite(offset):
        raise GpmImergHalfHourlyError(f"{dataset.name} scale/offset metadata is invalid.")
    return value * scale + offset


def _grid_index(dataset, lat_index, lon_index):
    names = _decode(dataset.attrs.get("DimensionNames", "")).replace(" ", "").lower().split(",")
    if len(names) == dataset.ndim and "lat" in names and "lon" in names:
        indices = []
        for name in names:
            if name == "time":
                indices.append(0)
            elif name == "lat":
                indices.append(lat_index)
            elif name == "lon":
                indices.append(lon_index)
            else:
                raise GpmImergHalfHourlyError(f"{dataset.name} has an unsupported dimension {name}.")
        return tuple(indices)
    if dataset.ndim == 3 and dataset.shape[0] == 1:
        # Documented IMERG V07 HDF5 layout is time,lon,lat.
        if dataset.shape[1] > lon_index and dataset.shape[2] > lat_index:
            return (0, lon_index, lat_index)
    if dataset.ndim == 2 and dataset.shape[0] > lat_index and dataset.shape[1] > lon_index:
        return (lat_index, lon_index)
    raise GpmImergHalfHourlyError(f"{dataset.name} dimensions do not match the IMERG coordinate grid.")


def extract_half_hourly(content: bytes, latitude: float, longitude: float) -> dict:
    """Extract one nearest 0.1-degree cell from an IMERG V07 half-hour HDF5 granule."""
    latitude = _coordinate(latitude, "latitude", -90, 90)
    longitude = _coordinate(longitude, "longitude", -180, 180)
    try:
        with h5py.File(io.BytesIO(content), "r") as handle:
            if "Grid" not in handle:
                raise GpmImergHalfHourlyError("IMERG file is missing the Grid group.")
            grid = handle["Grid"]
            required = ("lat", "lon", "precipitation", "randomError",
                        "precipitationQualityIndex", "time_bnds")
            for name in required:
                if name not in grid:
                    raise GpmImergHalfHourlyError(f"IMERG file is missing Grid/{name}.")
            lat = np.asarray(grid["lat"][:], dtype="float64").reshape(-1)
            lon = np.asarray(grid["lon"][:], dtype="float64").reshape(-1)
            if not lat.size or not lon.size or not np.isfinite(lat).all() or not np.isfinite(lon).all():
                raise GpmImergHalfHourlyError("IMERG latitude/longitude coordinates are invalid.")
            lat_index = int(np.argmin(np.abs(lat - latitude)))
            lon_target = longitude % 360 if np.nanmax(lon) > 180 else longitude
            lon_index = int(np.argmin(np.abs(lon - lon_target)))
            precip_ds = grid["precipitation"]
            error_ds = grid["randomError"]
            quality_ds = grid["precipitationQualityIndex"]
            # The interval conversion is valid only for the native rate units.
            for dataset in (precip_ds, error_ds):
                units = _decode(dataset.attrs.get("units", "")).strip().lower().replace(" ", "")
                if units not in {"mm/hr", "mm/hour", "mmh-1", "mmhr-1"}:
                    raise GpmImergHalfHourlyError(
                        f"{dataset.name} must declare precipitation-rate units in mm/hr; got {units or 'missing'}."
                    )
            rate = _read_value(precip_ds, _grid_index(precip_ds, lat_index, lon_index))
            error = _read_value(error_ds, _grid_index(error_ds, lat_index, lon_index))
            quality = _read_value(quality_ds, _grid_index(quality_ds, lat_index, lon_index))
            if rate is None or not 0 <= rate <= 1000:
                raise GpmImergHalfHourlyError("IMERG precipitation rate is missing or outside its valid range.")
            if error is not None and (error < 0 or error > 1000):
                raise GpmImergHalfHourlyError("IMERG random error is outside its valid range.")
            if quality is not None and not math.isfinite(quality):
                raise GpmImergHalfHourlyError("IMERG quality index is invalid.")
            bounds = np.asarray(grid["time_bnds"][:]).reshape(-1)
            if bounds.size != 2 or not np.isfinite(bounds.astype("float64")).all():
                raise GpmImergHalfHourlyError("IMERG time bounds are missing or invalid.")
            units = _decode(grid["time_bnds"].attrs.get("units", ""))
            if "seconds since 1980-01-06" not in units:
                raise GpmImergHalfHourlyError("IMERG time-bounds epoch is unexpected.")
            start = EPOCH + timedelta(seconds=float(bounds[0]))
            end = EPOCH + timedelta(seconds=float(bounds[1]))
            if (end - start).total_seconds() != HALF_HOUR_SECONDS:
                raise GpmImergHalfHourlyError("IMERG granule does not span exactly 30 minutes.")
            distance = math.sqrt(
                (float(lat[lat_index]) - latitude) ** 2
                + ((float(lon[lon_index]) - lon_target) * math.cos(math.radians(latitude))) ** 2
            ) * 111.32
            return {
                "time_start_utc": start.isoformat().replace("+00:00", "Z"),
                "time_end_utc": end.isoformat().replace("+00:00", "Z"),
                "precipitation_rate_mm_hr": rate,
                "precipitation_accumulation_mm_30min": rate * 0.5,
                "random_error_rate_mm_hr": error,
                "random_error_accumulation_mm_30min": error * 0.5 if error is not None else None,
                "precipitation_quality_index_raw": quality,
                "grid_latitude": float(lat[lat_index]),
                "grid_longitude": float(lon[lon_index]),
                "farm_to_grid_center_distance_km": round(distance, 3),
                "spatial_resolution_degrees": 0.1,
                "temporal_resolution_seconds": HALF_HOUR_SECONDS,
                "native_units": {"precipitation": "mm/hr", "randomError": "mm/hr"},
                "quality_index_interpretation": "raw provider index; no invented pass/fail threshold",
            }
    except OSError as exc:
        raise GpmImergHalfHourlyError("IMERG granule is not a readable HDF5/NetCDF4 file.") from exc


def fetch_gpm_imerg_half_hourly_run(
    latitude,
    longitude,
    target_start: datetime,
    *,
    run_type: str = "FINAL",
    max_lag_hours: float = 0.0,
    earthdata_token: str | None = None,
    session=None,
) -> dict:
    """Discover one exact Early, Late, or Final half-hourly granule via CMR."""

    latitude = _coordinate(latitude, "latitude", -90, 90)
    longitude = _coordinate(longitude, "longitude", -180, 180)
    normalized_run = str(run_type).strip().upper()
    if normalized_run not in RUN_PRODUCTS:
        raise GpmImergHalfHourlyError("run_type must be EARLY, LATE or FINAL.")
    product = RUN_PRODUCTS[normalized_run]
    if not isinstance(target_start, datetime) or target_start.tzinfo is None:
        raise GpmImergHalfHourlyError("target_start must be a timezone-aware datetime.")
    start = target_start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    if start.minute not in (0, 30):
        raise GpmImergHalfHourlyError("target_start must align to a UTC half-hour boundary.")
    if isinstance(max_lag_hours, bool) or not isinstance(max_lag_hours, (int, float)) or not math.isfinite(float(max_lag_hours)) or not 0 <= float(max_lag_hours) <= 48:
        raise GpmImergHalfHourlyError("max_lag_hours must be between 0 and 48.")
    search_start = start - timedelta(hours=float(max_lag_hours))
    end = start + timedelta(minutes=30)
    token = earthdata_token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise GpmImergHalfHourlyError("NASA_EARTHDATA_TOKEN_REQUIRED")
    params = {
        "short_name": product["short_name"],
        "version": VERSION,
        "temporal": search_start.strftime("%Y-%m-%dT%H:%M:%SZ") + "," + end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # A non-zero bbox avoids empty point-intersection results in CMR.
        "bounding_box": (
            f"{max(-180.0, longitude - 0.05)},"
            f"{max(-90.0, latitude - 0.05)},"
            f"{min(180.0, longitude + 0.05)},"
            f"{min(90.0, latitude + 0.05)}"
        ),
        "page_size": 20,
        "sort_key": "-start_date",
    }
    http = session or requests.Session()
    try:
        response = request_with_retries(
            http, "GET", CMR_GRANULES_URL, params=params, timeout=(15, 45),
            headers={"Accept": "application/json", "User-Agent": "RootPulse-Intelligence/1.0"},
        )
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise GpmImergHalfHourlyError(f"NASA CMR IMERG half-hour search failed ({type(exc).__name__}).") from exc
    entries = body.get("feed", {}).get("entry") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise GpmImergHalfHourlyError("NASA CMR response has no granule entry list.")
    selected = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_start = entry.get("time_start")
        try:
            parsed_start = datetime.fromisoformat(entry_start.replace("Z", "+00:00")).astimezone(timezone.utc)
        except (AttributeError, ValueError):
            continue
        # Select the latest published granule at or before the requested
        # interval, within the explicitly bounded lag window.
        if parsed_start > start or parsed_start < search_start:
            continue
        for link in entry.get("links", []):
            if not isinstance(link, dict) or "data#" not in str(link.get("rel", "")):
                continue
            href = link.get("href")
            if not isinstance(href, str):
                continue
            parsed = urlparse(href)
            host = parsed.hostname or ""
            allowed = (
                parsed.scheme == "https"
                and (host == EARTHDATA_CLOUD_HOST or host.endswith(LEGACY_GESDISC_SUFFIX))
                and parsed.path.lower().endswith((".hdf5", ".h5", ".nc4", ".nc", ".rt-h5", ".rt-h5.gz"))
            )
            if allowed:
                selected = (entry, href)
                break
        if selected:
            break
    if not selected:
        raise GpmImergHalfHourlyError(
            f"No accessible {product['short_name']} V07 granule found between "
            f"{search_start.isoformat()} and {end.isoformat()}."
        )
    entry, data_url = selected
    granule_id = str(entry.get("producer_granule_id") or entry.get("title") or "")
    expected_prefix = {
        "EARLY": "3B-HHR-E.",
        "LATE": "3B-HHR-L.",
        "FINAL": "3B-HHR.",
    }[normalized_run]
    if not granule_id.startswith(expected_prefix):
        raise GpmImergHalfHourlyError(
            f"CMR returned a granule inconsistent with the requested {normalized_run} run."
        )
    try:
        response = request_with_retries(
            http, "GET", data_url, timeout=(20, 180),
            headers={"Authorization": f"Bearer {token.strip()}", "Accept": "application/x-hdf5"},
            stream=True,
        )
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise GpmImergHalfHourlyError("IMERG half-hourly granule exceeds the download limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise GpmImergHalfHourlyError("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        raise GpmImergHalfHourlyError(f"IMERG half-hourly download failed ({type(exc).__name__}).") from exc
    evidence = extract_half_hourly(content, latitude, longitude)
    actual_start = datetime.fromisoformat(evidence["time_start_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    staleness_seconds = (start - actual_start).total_seconds()
    if staleness_seconds < 0 or staleness_seconds > float(max_lag_hours) * 3600:
        raise GpmImergHalfHourlyError("Downloaded IMERG granule is outside the permitted lag window.")
    return {
        "source_id": product["source_id"],
        "provider": "NASA GES DISC / GPM",
        "dataset": product["dataset"],
        "short_name": product["short_name"],
        "version": "07B",
        "doi": product["doi"],
        "run_type": normalized_run,
        "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
        "data_kind": "HALF_HOURLY_PRECIPITATION_RATE_AND_INTERVAL_ACCUMULATION_NOT_EFFECTIVE_RAINFALL",
        "granule_id": entry.get("producer_granule_id") or entry.get("title") or "UNKNOWN",
        "requested_interval_start_utc": start.isoformat().replace("+00:00", "Z"),
        "requested_interval_end_utc": end.isoformat().replace("+00:00", "Z"),
        "actual_interval_start_utc": evidence["time_start_utc"],
        "staleness_seconds": int(staleness_seconds),
        "max_lag_hours": float(max_lag_hours),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "evidence": evidence,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
        "limitations": [
            "0.1-degree grid-cell sampling is not a farm-polygon average.",
            "The product is a satellite/gauge merged estimate, not an in-situ rain gauge.",
            "The quality index is preserved raw; no universal pass/fail threshold is invented.",
            "Raw precipitation is not effective rainfall.",
        ],
    }


def fetch_gpm_imerg_final_half_hourly(
    latitude,
    longitude,
    target_start: datetime,
    *,
    earthdata_token: str | None = None,
    session=None,
) -> dict:
    """Backward-compatible wrapper for the Final half-hourly product."""
    return fetch_gpm_imerg_half_hourly_run(
        latitude, longitude, target_start, run_type="FINAL",
        earthdata_token=earthdata_token, session=session,
    )
