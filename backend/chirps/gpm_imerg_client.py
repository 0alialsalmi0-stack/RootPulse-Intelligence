"""NASA GPM IMERG V07 Final Daily point-sampling adapter.

Uses the daily mean precipitation-rate product GPM_3IMERGDF. Values are
mm/day rates, not event totals or effective rainfall. A free Earthdata Login
token is required for GES DISC data downloads.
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
SHORT_NAME = "GPM_3IMERGDF"
VERSION = "07"
DOI = "10.5067/GPM/IMERGDF/DAY/07"
EARTHDATA_CLOUD_HOST = "data.gesdisc.earthdata.nasa.gov"
ALLOWED_DATA_HOST_SUFFIX = ".gesdisc.eosdis.nasa.gov"
MAX_DOWNLOAD_BYTES = 60 * 1024 * 1024
FINAL_PRODUCT_CONSERVATIVE_LAG_DAYS = 120


class GpmImergError(RuntimeError):
    """IMERG discovery, authentication, download or validation error."""


def _coordinate(value, label, low, high):
    if isinstance(value, bool):
        raise GpmImergError(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise GpmImergError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise GpmImergError(f"{label} is outside its valid range.")
    return number


def _utc_date(value):
    if isinstance(value, datetime) or not isinstance(value, date):
        raise GpmImergError("target_date must be a calendar date.")
    return value


def _read_scalar(dataset, index):
    raw = dataset[index]
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise GpmImergError(f"{dataset.name} pixel is not numeric.") from exc
    if not math.isfinite(value):
        return None
    for key in ("_FillValue", "missing_value"):
        if key in dataset.attrs:
            try:
                if value == float(np.asarray(dataset.attrs[key]).reshape(-1)[0]):
                    return None
            except (TypeError, ValueError):
                pass
    scale = float(np.asarray(dataset.attrs.get("scale_factor", 1.0)).reshape(-1)[0])
    offset = float(np.asarray(dataset.attrs.get("add_offset", 0.0)).reshape(-1)[0])
    return value * scale + offset


def _extract(content, latitude, longitude):
    try:
        with h5py.File(io.BytesIO(content), "r") as handle:
            # Final Daily V07 stores the variables at the HDF5 root;
            # half-hourly V07B stores them under /Grid. Support the actual
            # distinct layouts without conflating the two product semantics.
            group = handle["Grid"] if "Grid" in handle else handle
            for name in ("lat", "lon", "precipitation", "precipitation_cnt", "randomError"):
                if name not in group:
                    raise GpmImergError(f"IMERG daily file is missing Grid/{name}.")
            lat = np.asarray(group["lat"][:], dtype="float64").reshape(-1)
            lon = np.asarray(group["lon"][:], dtype="float64").reshape(-1)
            if not lat.size or not lon.size or not np.isfinite(lat).all() or not np.isfinite(lon).all():
                raise GpmImergError("IMERG latitude/longitude coordinates are invalid.")
            lat_index = int(np.argmin(np.abs(lat - latitude)))
            # Normalize requested longitude to whichever convention the file uses.
            lon_target = longitude % 360 if np.nanmax(lon) > 180 else longitude
            lon_index = int(np.argmin(np.abs(lon - lon_target)))
            precip = group["precipitation"]
            count = group["precipitation_cnt"]
            error = group["randomError"]
            def index_for(dataset):
                # Respect the HDF5 dimension order. IMERG Daily commonly stores
                # (time, lon, lat), unlike many local rasters that use (lat, lon).
                raw_dimensions = dataset.attrs.get("DimensionNames")
                if isinstance(raw_dimensions, bytes):
                    raw_dimensions = raw_dimensions.decode("utf-8", errors="replace")
                if isinstance(raw_dimensions, str):
                    names = [name.strip().lower() for name in raw_dimensions.split(",")]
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
                                raise GpmImergError(
                                    f"{dataset.name} has unsupported dimension {name!r}."
                                )
                        return tuple(indices)
                if dataset.ndim == 3 and dataset.shape[0] == 1:
                    if dataset.shape[1:] == (len(lat), len(lon)):
                        return (0, lat_index, lon_index)
                    if dataset.shape[1:] == (len(lon), len(lat)):
                        return (0, lon_index, lat_index)
                if dataset.ndim == 2:
                    if dataset.shape == (len(lat), len(lon)):
                        return (lat_index, lon_index)
                    if dataset.shape == (len(lon), len(lat)):
                        return (lon_index, lat_index)
                raise GpmImergError(
                    f"{dataset.name} grid shape {dataset.shape} does not match "
                    f"lat={len(lat)}, lon={len(lon)}."
                )
            rate = _read_scalar(precip, index_for(precip))
            valid_count = _read_scalar(count, index_for(count))
            random_error = _read_scalar(error, index_for(error))
            if rate is None:
                raise GpmImergError("IMERG daily precipitation is missing at the selected grid cell.")
            if not 0 <= rate <= 1000:
                raise GpmImergError("IMERG daily precipitation rate is outside its valid range.")
            if valid_count is None or not 0 <= valid_count <= 48:
                raise GpmImergError("IMERG valid half-hourly sample count is missing or invalid.")
            if random_error is not None and (not math.isfinite(random_error) or random_error < 0):
                raise GpmImergError("IMERG random error is invalid.")
            distance_km = math.sqrt(
                (float(lat[lat_index]) - latitude) ** 2
                + ((float(lon[lon_index]) - lon_target) * math.cos(math.radians(latitude))) ** 2
            ) * 111.32
            return {
                "grid_latitude": float(lat[lat_index]),
                "grid_longitude": float(lon[lon_index]),
                "farm_to_grid_center_distance_km": round(distance_km, 3),
                "precipitation_rate_mm_day": rate,
                "valid_half_hourly_sample_count": int(valid_count),
                "random_error_mm_day": random_error,
                "daily_product_semantics": "mean precipitation rate over the day, expressed as mm/day; not a measured daily event total",
            }
    except KeyError as exc:
        try:
            with h5py.File(io.BytesIO(content), "r") as handle:
                top_level = list(handle.keys())
                grid_fields = list(handle["Grid"].keys()) if "Grid" in handle else []
        except OSError:
            top_level, grid_fields = [], []
        raise GpmImergError(
            f"IMERG daily HDF5 is readable but lacks an expected field {str(exc)!r}; "
            f"top_level={top_level}; Grid_fields={grid_fields}."
        ) from exc
    except (OSError, IndexError) as exc:
        signature = content[:16].hex()
        preview = content[:48].decode("ascii", errors="replace").replace("\\n", " ").replace("\\r", " ")
        raise GpmImergError(
            "IMERG download response is not a readable NetCDF4/HDF5 file "
            f"(signature={signature}; hdf5_error={str(exc)[:240]!r}; preview={preview!r})."
        ) from exc


def fetch_gpm_imerg_final_daily(
    latitude,
    longitude,
    target_date: date | None,
    *,
    as_of: date | None = None,
    lookback_days: int = 730,
    earthdata_token: str | None = None,
    session=None,
):
    """Fetch one V07 Final Daily IMERG grid cell for a historical date."""
    latitude = _coordinate(latitude, "latitude", -90, 90)
    longitude = _coordinate(longitude, "longitude", -180, 180)
    reference_date = _utc_date(as_of or datetime.now(timezone.utc).date())
    latest_allowed = reference_date - timedelta(
        days=FINAL_PRODUCT_CONSERVATIVE_LAG_DAYS
    )
    if isinstance(lookback_days, bool) or not isinstance(lookback_days, int) or not 120 <= lookback_days <= 3650:
        raise GpmImergError("lookback_days must be an integer from 120 to 3650.")
    if target_date is not None:
        target_date = _utc_date(target_date)
        if target_date < date(1998, 1, 1):
            raise GpmImergError("IMERG V07 daily record begins on 1998-01-01.")
        if target_date > latest_allowed:
            raise GpmImergError(
                "IMERG_FINAL_OUTSIDE_CONSERVATIVE_PUBLICATION_WINDOW"
            )
        search_start = target_date
        search_end = target_date
    else:
        # Ask CMR for the newest actually published Final granule in a bounded
        # historical window. This avoids assuming that the archive is current
        # exactly 120 days behind today.
        search_start = max(date(1998, 1, 1), reference_date - timedelta(days=lookback_days))
        search_end = latest_allowed
        if search_end < search_start:
            raise GpmImergError("IMERG latest-available search window is empty.")
    token = earthdata_token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise GpmImergError("NASA_EARTHDATA_TOKEN_REQUIRED")
    start = datetime.combine(search_start, datetime.min.time(), timezone.utc)
    end = datetime.combine(search_end + timedelta(days=1), datetime.min.time(), timezone.utc)
    params = {
        "short_name": SHORT_NAME,
        "version": VERSION,
        "temporal": start.strftime("%Y-%m-%dT%H:%M:%SZ") + "," + end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bounding_box": f"{longitude},{latitude},{longitude},{latitude}",
        "page_size": 20,
        "sort_key": "-start_date",
    }
    http = session or requests.Session()
    try:
        response = request_with_retries(
            http, "GET", CMR_GRANULES_URL,
            params=params,
            timeout=(15, 45),
            headers={"Accept": "application/json", "User-Agent": "RootPulse-Intelligence/1.0"},
        )
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise GpmImergError(f"NASA CMR IMERG search failed ({type(exc).__name__}).") from exc
    entries = body.get("feed", {}).get("entry") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise GpmImergError("NASA CMR IMERG response has no granule entry list.")
    candidates = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        links = entry.get("links")
        if not isinstance(links, list):
            continue
        for link in links:
            if not isinstance(link, dict) or not isinstance(link.get("href"), str):
                continue
            parsed = urlparse(link["href"])
            if (
                "data#" in str(link.get("rel", ""))
                and parsed.scheme == "https"
                and parsed.hostname
                and (parsed.hostname == EARTHDATA_CLOUD_HOST or parsed.hostname.endswith(ALLOWED_DATA_HOST_SUFFIX))
                and parsed.path.lower().endswith((".nc4", ".nc"))
            ):
                candidates.append((entry, link["href"]))
                break
    if not candidates:
        raise GpmImergError("No accessible GPM_3IMERGDF V07 granule found for the requested date and location.")
    entry, data_url = candidates[0]
    granule_id = entry.get("producer_granule_id") or entry.get("title") or "UNKNOWN"
    time_start = entry.get("time_start")
    try:
        granule_date = datetime.fromisoformat(time_start.replace("Z", "+00:00")).date()
    except (AttributeError, ValueError) as exc:
        raise GpmImergError("IMERG granule acquisition date is invalid.") from exc
    if target_date is not None and granule_date != target_date:
        raise GpmImergError("IMERG returned a granule for a different date.")
    if not search_start <= granule_date <= search_end:
        raise GpmImergError("IMERG returned a granule outside the requested publication window.")
    target_date = granule_date
    try:
        download = request_with_retries(
            http, "GET", data_url,
            timeout=(20, 180),
            headers={"Authorization": f"Bearer {token.strip()}", "Accept": "application/x-netcdf"},
            stream=True,
        )
        download.raise_for_status()
        chunks = []
        size = 0
        for chunk in download.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise GpmImergError("IMERG daily file exceeds configured download limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise GpmImergError("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        raise GpmImergError(f"IMERG download failed ({type(exc).__name__}).") from exc
    evidence = _extract(content, latitude, longitude)
    return {
        "source_id": "gpm_imerg_final_daily_v07",
        "provider": "NASA GES DISC / GPM",
        "dataset": "GPM IMERG Final Precipitation L3 1 day 0.1 degree V07",
        "short_name": SHORT_NAME,
        "version": VERSION,
        "doi": DOI,
        "run_type": "FINAL",
        "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
        "data_kind": "DAILY_MEAN_PRECIPITATION_RATE_NOT_EFFECTIVE_RAINFALL",
        "target_date": target_date.isoformat(),
        "granule_id": granule_id,
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "nominal_spatial_resolution_m": 11132,
        "temporal_resolution": "daily",
        "evidence": evidence,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
        "limitations": [
            "Final daily data have a multi-month publication delay; this connector is historical evidence only.",
            "A 0.1-degree grid cell is not a farm-boundary average.",
            "Daily precipitation is expressed as a mean rate in mm/day, not a directly measured event accumulation.",
            "No conversion to effective rainfall or irrigation runtime is performed.",
        ],
    }
