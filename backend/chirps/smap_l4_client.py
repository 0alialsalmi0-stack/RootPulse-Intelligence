"""NASA SMAP L4 (SPL4SMGP) root-zone and surface soil-moisture adapter.

Requires a free NASA Earthdata Login token supplied at runtime through
ROOTPULSE_EARTHDATA_TOKEN. Credentials are never stored in source control.
The product is a 9 km, 3-hourly land-data-assimilation estimate, not a
field measurement or a farm-scale observation.
"""
from __future__ import annotations

import io
import math
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import h5py
import numpy as np
import requests

from provider_resilience import request_with_retries
CMR_GRANULES_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
DATASET_SHORT_NAME = "SPL4SMGP"
DATASET_VERSION = "8"
CMR_DATASET_VERSION = "008"  # CMR requires the zero-padded collection version.
DATASET_DOI = "10.5067/T5RUATAQREF8"
NSIDC_DATA_HOSTS = {
    "n5eil01u.ecs.nsidc.org",
    "data.nsidc.earthdatacloud.nasa.gov",
}
MAX_DOWNLOAD_BYTES = 250 * 1024 * 1024


class SmapL4Error(RuntimeError):
    """SMAP L4 discovery, authentication, download or validation error."""


def _utc_datetime(value, label):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SmapL4Error(f"{label} must be a timezone-aware datetime.")
    return value.astimezone(timezone.utc)


def _coordinate(value, label, low, high):
    if isinstance(value, bool):
        raise SmapL4Error(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SmapL4Error(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise SmapL4Error(f"{label} is outside its valid range.")
    return number


def _attribute_text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, np.ndarray):
        return [_attribute_text(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _dataset_value(dataset, row, column):
    if dataset.ndim == 2:
        raw = dataset[row, column]
    elif dataset.ndim == 3 and dataset.shape[0] == 1:
        raw = dataset[0, row, column]
    elif dataset.ndim == 3 and dataset.shape[-1] == 1:
        raw = dataset[row, column, 0]
    else:
        raise SmapL4Error(f"{dataset.name} has an unsupported spatial subset shape.")
    if np.ma.is_masked(raw):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise SmapL4Error(f"{dataset.name} pixel is not numeric.") from exc
    if not math.isfinite(value):
        return None
    attrs = dataset.attrs
    for key in ("_FillValue", "missing_value"):
        if key in attrs:
            fill = np.asarray(attrs[key]).reshape(-1)[0]
            try:
                if value == float(fill):
                    return None
            except (TypeError, ValueError):
                pass
    scale = float(np.asarray(attrs.get("scale_factor", 1.0)).reshape(-1)[0])
    offset = float(np.asarray(attrs.get("add_offset", 0.0)).reshape(-1)[0])
    if not math.isfinite(scale) or not math.isfinite(offset):
        raise SmapL4Error(f"{dataset.name} scale/offset metadata is invalid.")
    value = value * scale + offset
    if not math.isfinite(value):
        return None
    return value


def _nearest_grid_cell(latitude_grid, longitude_grid, latitude, longitude):
    lat = np.asarray(latitude_grid, dtype="float64")
    lon = np.asarray(longitude_grid, dtype="float64")
    if lat.ndim == 1 and lon.ndim == 1:
        lat, lon = np.meshgrid(lat, lon, indexing="ij")
    if lat.shape != lon.shape or lat.ndim != 2:
        raise SmapL4Error("SMAP cell_lat/cell_lon grids are missing or incompatible.")
    valid = (
        np.isfinite(lat) & np.isfinite(lon)
        & (lat >= -85.1) & (lat <= 85.1)
        & (lon >= -180.1) & (lon <= 180.1)
    )
    if not np.any(valid):
        raise SmapL4Error("SMAP geolocation grid has no valid coordinates.")
    # Equirectangular distance is sufficient for choosing the nearest 9 km
    # grid centre; cos(latitude) scales longitude differences.
    dlat = lat - latitude
    dlon = (lon - longitude) * math.cos(math.radians(latitude))
    distance2 = dlat * dlat + dlon * dlon
    distance2[~valid] = np.inf
    row, column = np.unravel_index(int(np.argmin(distance2)), distance2.shape)
    distance_km = math.sqrt(float(distance2[row, column])) * 111.32
    if not math.isfinite(distance_km) or distance_km > 20:
        raise SmapL4Error("No SMAP grid cell is sufficiently close to the farm coordinate.")
    return int(row), int(column), float(lat[row, column]), float(lon[row, column]), distance_km


def _extract_hdf5(content, latitude, longitude, granule_id):
    try:
        with h5py.File(io.BytesIO(content), "r") as handle:
            discovered = {}
            def visit(name, item):
                if isinstance(item, h5py.Dataset):
                    discovered.setdefault(name.split("/")[-1].lower(), item)
            handle.visititems(visit)

            def find_dataset(candidates, basename):
                for candidate in candidates:
                    if candidate in handle:
                        return handle[candidate]
                return discovered.get(basename.lower())

            latitude_dataset = find_dataset(("/cell_lat", "/Grid/lat", "/lat", "/latitude"), "cell_lat")
            longitude_dataset = find_dataset(("/cell_lon", "/Grid/lon", "/lon", "/longitude"), "cell_lon")
            if latitude_dataset is None:
                latitude_dataset = discovered.get("lat")
                if latitude_dataset is None:
                    latitude_dataset = discovered.get("latitude")
            if longitude_dataset is None:
                longitude_dataset = discovered.get("lon")
                if longitude_dataset is None:
                    longitude_dataset = discovered.get("longitude")
            root_dataset = find_dataset(
                ("/Geophysical_Data/sm_rootzone", "/sm_rootzone"),
                "sm_rootzone",
            )
            surface_dataset = find_dataset(
                ("/Geophysical_Data/sm_surface", "/sm_surface"),
                "sm_surface",
            )
            if any(item is None for item in (latitude_dataset, longitude_dataset, root_dataset, surface_dataset)):
                raise SmapL4Error("SMAP subset lacks required geophysical or geolocation datasets.")
            row, column, grid_lat, grid_lon, distance_km = _nearest_grid_cell(
                latitude_dataset[:],
                longitude_dataset[:],
                latitude,
                longitude,
            )
            root_value = _dataset_value(root_dataset, row, column)
            surface_value = _dataset_value(surface_dataset, row, column)
            if root_value is None or surface_value is None:
                raise SmapL4Error("SMAP soil-moisture pixel is missing or fill-valued.")
            if not 0.0 <= root_value <= 1.0 or not 0.0 <= surface_value <= 1.0:
                raise SmapL4Error("SMAP volumetric soil moisture is outside 0–1 m³/m³.")
            root_units = _attribute_text(root_dataset.attrs.get("units"))
            surface_units = _attribute_text(surface_dataset.attrs.get("units"))
            if not isinstance(root_units, str) or not any(token in root_units.lower() for token in ("m3", "m^3", "m**3")):
                raise SmapL4Error("SMAP root-zone moisture units are absent or not volumetric.")
            if not isinstance(surface_units, str) or not any(token in surface_units.lower() for token in ("m3", "m^3", "m**3")):
                raise SmapL4Error("SMAP surface moisture units are absent or not volumetric.")
            return {
                "grid_row": row,
                "grid_column": column,
                "grid_latitude": grid_lat,
                "grid_longitude": grid_lon,
                "farm_to_grid_center_distance_km": round(distance_km, 3),
                "root_zone_soil_moisture_m3_m3": root_value,
                "surface_soil_moisture_m3_m3": surface_value,
                "root_zone_depth": "0-100 cm vertical average",
                "surface_depth": "0-5 cm vertical average",
                "root_zone_units": root_units,
                "surface_units": surface_units,
                "root_zone_dataset_attributes": {
                    key: _attribute_text(value) for key, value in root_dataset.attrs.items()
                },
                "surface_dataset_attributes": {
                    key: _attribute_text(value) for key, value in surface_dataset.attrs.items()
                },
                "granule_id": granule_id,
            }
    except OSError as exc:
        raise SmapL4Error("Downloaded SMAP granule is not a valid readable HDF5 file.") from exc



def summarize_smap_l4_polygon_cells(content: bytes, geometry: dict, granule_id: str):
    """Summarize native SMAP cell-centre samples inside a farm polygon.

    This is an explicit centre-in-polygon sample summary, not an area-weighted
    polygon mean: Harmony's delivered geolocation grid may be irregular and
    this adapter does not infer cell footprints from centres. If no cell centre
    falls inside a small polygon, return PARTIAL_SPATIAL_SUPPORT and no usable
    mean rather than promoting a centroid proxy to a farm average.
    """
    from shapely.geometry import Point, shape

    if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise SmapL4Error("SMAP farm geometry must be a GeoJSON Polygon or MultiPolygon.")
    try:
        polygon = shape(geometry)
    except Exception as exc:
        raise SmapL4Error("SMAP farm geometry is invalid GeoJSON.") from exc
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise SmapL4Error("SMAP farm geometry must be valid and non-empty.")
    west, south, east, north = polygon.bounds
    if west < -180 or east > 180 or south < -85.044 or north > 85.044:
        raise SmapL4Error("SMAP farm geometry must use valid WGS84 coordinates.")

    try:
        with h5py.File(io.BytesIO(content), "r") as handle:
            discovered = {}
            def visit(name, item):
                if isinstance(item, h5py.Dataset):
                    discovered.setdefault(name.split("/")[-1].lower(), item)
            handle.visititems(visit)
            def find_dataset(paths, basename):
                for path in paths:
                    if path in handle:
                        return handle[path]
                return discovered.get(basename.lower())
            lat_ds = find_dataset(("/cell_lat", "/Grid/lat", "/lat", "/latitude"), "cell_lat")
            lon_ds = find_dataset(("/cell_lon", "/Grid/lon", "/lon", "/longitude"), "cell_lon")
            root_ds = find_dataset(("/Geophysical_Data/sm_rootzone", "/sm_rootzone"), "sm_rootzone")
            surface_ds = find_dataset(("/Geophysical_Data/sm_surface", "/sm_surface"), "sm_surface")
            if any(ds is None for ds in (lat_ds, lon_ds, root_ds, surface_ds)):
                raise SmapL4Error("SMAP polygon subset lacks required geophysical or geolocation datasets.")
            lat = np.asarray(lat_ds[:], dtype="float64")
            lon = np.asarray(lon_ds[:], dtype="float64")
            if lat.ndim == lon.ndim == 1:
                lat, lon = np.meshgrid(lat, lon, indexing="ij")
            if lat.ndim != 2 or lat.shape != lon.shape:
                raise SmapL4Error("SMAP polygon geolocation arrays have incompatible shapes.")
            def value_at(dataset, row, col):
                return _dataset_value(dataset, row, col)
            centres = []
            root_samples = []
            surface_samples = []
            for row in range(lat.shape[0]):
                for col in range(lat.shape[1]):
                    y, x = float(lat[row, col]), float(lon[row, col])
                    if not math.isfinite(x) or not math.isfinite(y):
                        continue
                    if not polygon.covers(Point(x, y)):
                        continue
                    centres.append({"row": row, "column": col, "latitude": y, "longitude": x})
                    root = value_at(root_ds, row, col)
                    surface = value_at(surface_ds, row, col)
                    if root is not None and 0 <= root <= 1:
                        root_samples.append({**centres[-1], "value_m3_m3": root})
                    if surface is not None and 0 <= surface <= 1:
                        surface_samples.append({**centres[-1], "value_m3_m3": surface})

            expected = len(centres)
            root_values = np.asarray([item["value_m3_m3"] for item in root_samples], dtype="float64")
            surface_values = np.asarray([item["value_m3_m3"] for item in surface_samples], dtype="float64")
            result = {
                "source_id": "nasa_smap_l4_smgp_v8_harmony_subset",
                "granule_id": granule_id,
                "spatial_support_status": "PARTIAL_SPATIAL_SUPPORT",
                "spatial_method": "CELL_CENTRE_IN_POLYGON_UNWEIGHTED",
                "expected_cell_centres_in_polygon": expected,
                "root_zone_valid_cell_count": len(root_samples),
                "root_zone_valid_fraction": (len(root_samples) / expected) if expected else 0.0,
                "surface_valid_cell_count": len(surface_samples),
                "surface_valid_fraction": (len(surface_samples) / expected) if expected else 0.0,
                "valid_cell_count": len(root_samples),
                "valid_fraction": (len(root_samples) / expected) if expected else 0.0,
                "root_zone_mean_m3_m3": float(np.mean(root_values)) if len(root_values) else None,
                "root_zone_median_m3_m3": float(np.median(root_values)) if len(root_values) else None,
                "root_zone_min_m3_m3": float(np.min(root_values)) if len(root_values) else None,
                "root_zone_max_m3_m3": float(np.max(root_values)) if len(root_values) else None,
                "surface_mean_m3_m3": float(np.mean(surface_values)) if len(surface_values) else None,
                "surface_median_m3_m3": float(np.median(surface_values)) if len(surface_values) else None,
                "surface_min_m3_m3": float(np.min(surface_values)) if len(surface_values) else None,
                "surface_max_m3_m3": float(np.max(surface_values)) if len(surface_values) else None,
                "root_zone_cell_samples": root_samples,
                "surface_cell_samples": surface_samples,
                "cell_centres": centres,
                "nominal_spatial_resolution_m": 9000,
                "operational_recommendation_allowed": False,
                "limitation": "Equal-weight cell-centre sample summaries only; not area-weighted cell-footprint integration or field measurement.",
            }
            if not expected:
                result["limitation"] = "No native SMAP cell centre falls inside the farm polygon; no centroid proxy is promoted to a polygon mean."
            return result
    except OSError as exc:
        raise SmapL4Error("SMAP polygon subset is not a readable HDF5/NetCDF file.") from exc


def fetch_smap_l4_soil_moisture(
    latitude,
    longitude,
    *,
    as_of: datetime | None = None,
    lookback_hours: int = 72,
    earthdata_token: str | None = None,
    session=None,
):
    """Fetch the newest available SPL4SMGP V8 granule intersecting a farm point."""
    latitude = _coordinate(latitude, "latitude", -85.044, 85.044)
    longitude = _coordinate(longitude, "longitude", -180.0, 180.0)
    end = _utc_datetime(as_of or datetime.now(timezone.utc), "as_of")
    if isinstance(lookback_hours, bool) or not isinstance(lookback_hours, int) or not 3 <= lookback_hours <= 168:
        raise SmapL4Error("lookback_hours must be an integer from 3 to 168.")
    token = earthdata_token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise SmapL4Error("NASA_EARTHDATA_TOKEN_REQUIRED")
    start = end - timedelta(hours=lookback_hours)
    http = session or requests.Session()
    params = {
        "short_name": DATASET_SHORT_NAME,
        "version": CMR_DATASET_VERSION,
        "temporal": (
            start.strftime("%Y-%m-%dT%H:%M:%SZ")
            + ","
            + end.strftime("%Y-%m-%dT%H:%M:%SZ")
        ),
        # Use a small non-zero search box around the farm. CMR can return
        # empty results for a zero-area point bbox even for global grids.
        "bounding_box": (
            f"{max(-180.0, longitude - 0.05)},"
            f"{max(-85.044, latitude - 0.05)},"
            f"{min(180.0, longitude + 0.05)},"
            f"{min(85.044, latitude + 0.05)}"
        ),
        "page_size": 20,
        "sort_key": "-start_date",
    }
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
        raise SmapL4Error(f"NASA CMR granule search failed ({type(exc).__name__}).") from exc
    entries = body.get("feed", {}).get("entry") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise SmapL4Error("NASA CMR response has no granule entry list.")
    candidates = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        links = entry.get("links")
        if not isinstance(links, list):
            continue
        data_urls = [
            link.get("href") for link in links
            if isinstance(link, dict)
            and isinstance(link.get("href"), str)
            and "data#" in str(link.get("rel", ""))
            and urlparse(link["href"]).scheme == "https"
            and urlparse(link["href"]).hostname in NSIDC_DATA_HOSTS
            and link["href"].lower().endswith(".h5")
        ]
        if data_urls:
            candidates.append((entry, data_urls[0]))
    if not candidates:
        raise SmapL4Error("No accessible SPL4SMGP V8 granule intersects the requested farm/time window.")
    entry, data_url = candidates[0]
    granule_id = entry.get("producer_granule_id") or entry.get("title") or "UNKNOWN"
    acquired = entry.get("time_start")
    try:
        acquired_dt = datetime.fromisoformat(acquired.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (AttributeError, ValueError) as exc:
        raise SmapL4Error("NASA CMR granule acquisition time is invalid.") from exc
    if acquired_dt > end or acquired_dt < start:
        raise SmapL4Error("NASA CMR returned a granule outside the requested time window.")
    try:
        download = request_with_retries(
            http, "GET", data_url,
            timeout=(20, 180),
            headers={"Authorization": f"Bearer {token.strip()}", "Accept": "application/x-hdf5"},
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
                raise SmapL4Error("SMAP granule exceeds the configured download size limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise SmapL4Error("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        raise SmapL4Error(f"NASA SMAP granule download failed ({type(exc).__name__}).") from exc
    evidence = _extract_hdf5(content, latitude, longitude, granule_id)
    return {
        "source_id": "nasa_smap_l4_smgp_v8",
        "provider": "NASA NSIDC DAAC",
        "dataset": "SMAP L4 Global 3-hourly 9 km EASE-Grid Surface and Root Zone Soil Moisture Geophysical Data",
        "dataset_short_name": DATASET_SHORT_NAME,
        "dataset_version": DATASET_VERSION,
        "doi": DATASET_DOI,
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "ASSIMILATED_LAND_DATA_MODEL_SOIL_MOISTURE_NOT_FIELD_OBSERVATION",
        "acquired_at_utc": acquired_dt.isoformat().replace("+00:00", "Z"),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "native_grid": "EASE-Grid 2.0 Global, EPSG:6933",
        "nominal_spatial_resolution_m": 9000,
        "temporal_resolution_hours": 3,
        "evidence": evidence,
        "polygon_evidence": None,
        "quality_flags": {
            "product_quality_flag_dataset_present": False,
            "note": "The selected SPL4SMGP geophysical granule does not expose a single universal per-pixel pass/fail flag in this adapter. Preserve dataset attributes and assess product QA documentation separately.",
        },
        "representativeness_limitations": [
            "The nearest 9 km cell is not a farm-boundary average and may mix land cover and soil conditions.",
            "Root-zone value is a model/assimilation estimate for the 0-100 cm layer, not a direct in-situ measurement.",
            "A grid-cell estimate must not be interpreted as farm-scale sensor precision.",
        ],
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }


HARMONY_BASE_URL = "https://harmony.earthdata.nasa.gov"
HARMONY_COVERAGE_URL = (
    HARMONY_BASE_URL
    + "/SPL4SMGP/ogc-api-coverages/1.0.0/collections/parameter_vars/coverage/rangeset"
)
MAX_HARMONY_RESULT_BYTES = 20 * 1024 * 1024


def _harmony_job_result(session, response, token, *, max_polls=30, poll_interval=1.0, sleep=None):
    """Resolve a synchronous Harmony response or a bounded asynchronous job."""
    import time
    import zipfile
    from urllib.parse import urljoin, urlparse

    content_type = str(getattr(response, "headers", {}).get("Content-Type", "")).lower()
    content = getattr(response, "content", b"") or b""
    if response.status_code == 200 and (
        "netcdf" in content_type or content.startswith(b"\x89HDF") or content.startswith(b"CDF")
    ):
        if len(content) > MAX_HARMONY_RESULT_BYTES:
            raise SmapL4Error("Harmony SMAP subset exceeds the 20 MB safety limit.")
        return content
    payload = None
    if "json" in content_type or response.status_code in (202, 201):
        try:
            payload = response.json()
        except ValueError:
            payload = None
    location = getattr(response, "headers", {}).get("Location")
    job_id = payload.get("jobID") if isinstance(payload, dict) else None
    if not location and job_id:
        location = f"{HARMONY_BASE_URL}/jobs/{job_id}"
    if response.status_code not in (200, 201, 202) or not location:
        raise SmapL4Error(
            f"NASA Harmony did not return a NetCDF subset or a trackable job (HTTP {response.status_code})."
        )
    status_url = urljoin(HARMONY_BASE_URL + "/", location)
    pause = sleep or time.sleep
    for _ in range(max_polls):
        status_response = request_with_retries(
            session, "GET", status_url,
            timeout=(15, 45),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        status_response.raise_for_status()
        try:
            status_payload = status_response.json()
        except ValueError as exc:
            raise SmapL4Error("NASA Harmony job status response is not JSON.") from exc
        status = str(status_payload.get("status", "")).lower()
        if status in {"failed", "canceled", "cancelled", "aborted"}:
            raise SmapL4Error(f"NASA Harmony subset job ended with status {status}.")
        if status in {"successful", "complete", "completed"}:
            links = status_payload.get("links", [])
            if not isinstance(links, list):
                links = []
            result_links = [
                item for item in links
                if isinstance(item, dict)
                and isinstance(item.get("href"), str)
                and (
                    "data" in str(item.get("rel", "")).lower()
                    or "result" in str(item.get("rel", "")).lower()
                    or item["href"].lower().endswith((".nc", ".nc4", ".h5", ".zip"))
                )
            ]
            if not result_links:
                raise SmapL4Error("NASA Harmony job completed but returned no data link.")
            for item in result_links:
                result_url = urljoin(HARMONY_BASE_URL + "/", item["href"])
                host = urlparse(result_url).hostname or ""
                result_headers = (
                    {"Authorization": f"Bearer {token}", "Accept": "application/netcdf"}
                    if host.endswith("earthdata.nasa.gov")
                    else {"Accept": "application/netcdf"}
                )
                result_response = request_with_retries(
                    session, "GET", result_url,
                    timeout=(20, 120),
                    headers=result_headers,
                    stream=False,
                )
                result_response.raise_for_status()
                result_content = getattr(result_response, "content", b"") or b""
                if len(result_content) > MAX_HARMONY_RESULT_BYTES:
                    raise SmapL4Error("Harmony SMAP subset exceeds the 20 MB safety limit.")
                if result_content.startswith(b"PK"):
                    try:
                        with zipfile.ZipFile(io.BytesIO(result_content)) as archive:
                            candidates = [
                                name for name in archive.namelist()
                                if name.lower().endswith((".nc", ".nc4", ".h5"))
                            ]
                            if candidates:
                                return archive.read(candidates[0])
                    except zipfile.BadZipFile as exc:
                        raise SmapL4Error("Harmony result archive is invalid.") from exc
                if (
                    "netcdf" in str(getattr(result_response, "headers", {}).get("Content-Type", "")).lower()
                    or result_content.startswith(b"\x89HDF")
                    or result_content.startswith(b"CDF")
                ):
                    return result_content
            raise SmapL4Error("NASA Harmony completed without a readable NetCDF/HDF5 subset.")
        pause(poll_interval)
    raise SmapL4Error("NASA Harmony subset job exceeded the bounded polling window.")


def fetch_smap_l4_harmony_subset(
    latitude,
    longitude,
    *,
    as_of: datetime | None = None,
    lookback_hours: int = 72,
    earthdata_token: str | None = None,
    session=None,
    sleep=None,
    geometry: dict | None = None,
):
    """Fetch SMAP L4 for a farm point and, when supplied, summarize cell centres inside its polygon."""
    import time

    latitude = _coordinate(latitude, "latitude", -85.044, 85.044)
    longitude = _coordinate(longitude, "longitude", -180.0, 180.0)
    end = _utc_datetime(as_of or datetime.now(timezone.utc), "as_of")
    if isinstance(lookback_hours, bool) or not isinstance(lookback_hours, int) or not 3 <= lookback_hours <= 168:
        raise SmapL4Error("lookback_hours must be an integer from 3 to 168.")
    token = earthdata_token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise SmapL4Error("NASA_EARTHDATA_TOKEN_REQUIRED")
    start = end - timedelta(hours=lookback_hours)
    # Request the farm polygon bounds when available, with a small margin
    # for native cell centres. The polygon summary below remains explicitly
    # unweighted and partial; the bounding box is not itself a farm average.
    if geometry is not None:
        from shapely.geometry import shape
        if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise SmapL4Error("SMAP farm geometry must be a GeoJSON Polygon or MultiPolygon.")
        try:
            polygon = shape(geometry)
        except Exception as exc:
            raise SmapL4Error("SMAP farm geometry is invalid GeoJSON.") from exc
        if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
            raise SmapL4Error("SMAP farm geometry must be valid and non-empty.")
        west, south, east, north = polygon.bounds
        if west < -180 or east > 180 or south < -85.044 or north > 85.044:
            raise SmapL4Error("SMAP farm geometry must use valid WGS84 coordinates.")
        margin = 0.05
        south = max(-85.044, south - margin)
        north = min(85.044, north + margin)
        west = max(-180.0, west - margin)
        east = min(180.0, east + margin)
    else:
        half = 0.05
        south = max(-85.044, latitude - half)
        north = min(85.044, latitude + half)
        west = max(-180.0, longitude - half)
        east = min(180.0, longitude + half)
    http = session or requests.Session()
    params = {
        "short_name": DATASET_SHORT_NAME,
        "version": CMR_DATASET_VERSION,
        "temporal": (
            start.strftime("%Y-%m-%dT%H:%M:%SZ")
            + ","
            + end.strftime("%Y-%m-%dT%H:%M:%SZ")
        ),
        "bounding_box": f"{west:.5f},{south:.5f},{east:.5f},{north:.5f}",
        "page_size": 20,
        "sort_key": "-start_date",
    }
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
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise SmapL4Error("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        raise SmapL4Error(f"NASA CMR SMAP granule search failed ({type(exc).__name__}).") from exc
    entries = body.get("feed", {}).get("entry") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise SmapL4Error("NASA CMR response has no SMAP granule entry list.")
    candidates = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        granule_name = entry.get("producer_granule_id") or entry.get("title")
        if not isinstance(granule_name, str) or not granule_name.strip():
            continue
        acquired = entry.get("time_start")
        try:
            acquired_dt = datetime.fromisoformat(acquired.replace("Z", "+00:00")).astimezone(timezone.utc)
        except (AttributeError, ValueError):
            continue
        if start <= acquired_dt <= end:
            candidates.append((acquired_dt, granule_name))
    if not candidates:
        raise SmapL4Error("No SPL4SMGP V8 granule intersects the requested farm/time window.")
    acquired_dt, granule_name = max(candidates, key=lambda item: item[0])
    query = {
        "granuleName": granule_name,
        # Harmony parameter_vars requires the UMM-Var names in the separate
        # variable query parameter.
        "variable": "V3707348437-NSIDC_CPRD,V3707348718-NSIDC_CPRD",
        "subset": [f"lat({south:.5f}:{north:.5f})", f"lon({west:.5f}:{east:.5f})"],
        "format": "application/netcdf",
        "maxResults": 1,
        "skipPreview": "true",
        "ignoreErrors": "false",
    }
    try:
        harmony_response = request_with_retries(
            http, "GET", HARMONY_COVERAGE_URL,
            params=query,
            timeout=(20, 120),
            headers={"Authorization": f"Bearer {token.strip()}", "Accept": "application/netcdf"},
        )
        if harmony_response.status_code not in (200, 201, 202):
            status = harmony_response.status_code
            if status in (401, 403):
                raise SmapL4Error("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED")
            harmony_response.raise_for_status()
        content = _harmony_job_result(
            http, harmony_response, token.strip(),
            max_polls=30, poll_interval=1.0, sleep=sleep,
        )
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise SmapL4Error("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        content_type = str(getattr(response, "headers", {}).get("Content-Type", "unknown"))
        body_preview = str(getattr(response, "text", ""))[:500].replace("\\n", " ").replace("\\r", " ")
        raise SmapL4Error(
            f"NASA Harmony SMAP subset failed (HTTP {status or 'unknown'}; "
            f"content-type={content_type}; response={body_preview!r})."
        ) from exc
    evidence = _extract_hdf5(content, latitude, longitude, granule_name)
    polygon_evidence = (
        summarize_smap_l4_polygon_cells(content, geometry, granule_name)
        if geometry is not None else None
    )
    return {
        "source_id": "nasa_smap_l4_smgp_v8_harmony_subset",
        "provider": "NASA NSIDC DAAC / Harmony",
        "dataset": "SMAP L4 Global 3-hourly 9 km EASE-Grid Surface and Root Zone Soil Moisture Geophysical Data",
        "dataset_short_name": DATASET_SHORT_NAME,
        "dataset_version": DATASET_VERSION,
        "doi": DATASET_DOI,
        "access_method": "NASA Harmony spatial and variable subset; not full global granule download",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "ASSIMILATED_LAND_DATA_MODEL_SOIL_MOISTURE_NOT_FIELD_OBSERVATION",
        "acquired_at_utc": acquired_dt.isoformat().replace("+00:00", "Z"),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "native_grid": "EASE-Grid 2.0 Global, EPSG:6933",
        "nominal_spatial_resolution_m": 9000,
        "temporal_resolution_hours": 3,
        "evidence": evidence,
        "polygon_evidence": polygon_evidence,
        "quality_flags": {
            "product_quality_flag_dataset_present": False,
            "note": "The selected geophysical variables preserve source attributes; product-specific diagnostics are not decoded as a universal pass/fail flag.",
        },
        "representativeness_limitations": [
            "The nearest 9 km cell is not a farm-boundary average and may mix land cover and soil conditions.",
            "Root-zone value is a model/assimilation estimate for the 0-100 cm layer, not a direct in-situ measurement.",
            "A grid-cell estimate must not be interpreted as farm-scale sensor precision.",
        ],
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }
