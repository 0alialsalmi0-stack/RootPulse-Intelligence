"""Area-weighted GPM IMERG half-hourly precipitation aggregation over a basin."""
from __future__ import annotations

import io
import math
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import h5py
import requests
import numpy as np
from shapely.geometry import box, shape
from shapely.ops import transform as shapely_transform

from gpm_imerg_half_hourly import (
    CMR_GRANULES_URL,
    EARTHDATA_CLOUD_HOST,
    LEGACY_GESDISC_SUFFIX,
    MAX_DOWNLOAD_BYTES,
    RUN_PRODUCTS,
    VERSION,
    EPOCH,
    GpmImergHalfHourlyError,
    _decode,
    _grid_index,
    _read_value,
)
from provider_resilience import request_with_retries


class GpmImergBasinAggregationError(ValueError):
    """Raised when basin geometry or IMERG grid evidence is invalid."""


def aggregate_imerg_basin_half_hourly(
    content: bytes,
    basin_geometry: dict,
    *,
    catchment_id: str,
    maximum_candidate_cells: int = 20000,
) -> dict:
    """Calculate area-weighted basin mean from one IMERG HDF5 half-hour granule.

    Cell intersection areas are measured in longitude/latitude degree space
    and weighted by cos(latitude), which approximates spherical cell area for
    the small 0.1-degree IMERG cells. The output preserves valid-area coverage;
    it never fills missing cells or treats them as zero rainfall.
    """
    if not isinstance(content, (bytes, bytearray)) or not content:
        raise GpmImergBasinAggregationError("IMERG granule content must be non-empty bytes.")
    if not isinstance(catchment_id, str) or not catchment_id.strip():
        raise GpmImergBasinAggregationError("catchment_id must be a non-empty string.")
    if not isinstance(basin_geometry, dict):
        raise GpmImergBasinAggregationError("basin_geometry must be a GeoJSON Polygon or MultiPolygon.")
    try:
        basin = shape(basin_geometry)
    except Exception as exc:
        raise GpmImergBasinAggregationError("basin_geometry is invalid GeoJSON.") from exc
    if basin.geom_type not in {"Polygon", "MultiPolygon"} or basin.is_empty or not basin.is_valid:
        raise GpmImergBasinAggregationError("A valid non-empty Polygon or MultiPolygon is required.")
    if basin.bounds[2] - basin.bounds[0] > 180:
        raise GpmImergBasinAggregationError("Antimeridian-crossing basin geometries are not supported.")
    if not (-180 <= basin.bounds[0] < basin.bounds[2] <= 180
            and -90 <= basin.bounds[1] < basin.bounds[3] <= 90):
        raise GpmImergBasinAggregationError("Basin geometry must use WGS84 longitude/latitude coordinates.")
    if isinstance(maximum_candidate_cells, bool) or not isinstance(maximum_candidate_cells, int) or not 1 <= maximum_candidate_cells <= 100000:
        raise GpmImergBasinAggregationError("maximum_candidate_cells must be an integer from 1 to 100000.")

    try:
        with h5py.File(io.BytesIO(content), "r") as handle:
            if "Grid" not in handle:
                raise GpmImergBasinAggregationError("IMERG file is missing the Grid group.")
            grid = handle["Grid"]
            required = ("lat", "lon", "precipitation", "randomError",
                        "precipitationQualityIndex", "time_bnds")
            for name in required:
                if name not in grid:
                    raise GpmImergBasinAggregationError(f"IMERG file is missing Grid/{name}.")
            lat = np.asarray(grid["lat"][:], dtype=np.float64).reshape(-1)
            lon = np.asarray(grid["lon"][:], dtype=np.float64).reshape(-1)
            if lat.size < 2 or lon.size < 2 or not np.isfinite(lat).all() or not np.isfinite(lon).all():
                raise GpmImergBasinAggregationError("IMERG latitude/longitude coordinates are invalid.")
            lat_diffs = np.diff(lat)
            lon_diffs = np.diff(lon)
            lat_step = float(np.median(np.abs(lat_diffs)))
            lon_step = float(np.median(np.abs(lon_diffs)))
            if (lat_step <= 0 or lon_step <= 0
                    or np.max(np.abs(np.abs(lat_diffs) - lat_step)) > 1e-5
                    or np.max(np.abs(np.abs(lon_diffs) - lon_step)) > 1e-5):
                raise GpmImergBasinAggregationError("IMERG coordinate grid is not regular.")
            if not (0.09 <= lat_step <= 0.11 and 0.09 <= lon_step <= 0.11):
                raise GpmImergBasinAggregationError("IMERG grid spacing is not the expected 0.1 degree.")

            lon_target_basin = basin
            if np.nanmax(lon) > 180 and basin.bounds[0] < 0:
                lon_target_basin = shapely_transform(
                    lambda x, y, z=None: (np.asarray(x) % 360.0, y), basin
                )
            elif np.nanmax(lon) <= 180 and basin.bounds[2] > 180:
                lon_target_basin = shapely_transform(
                    lambda x, y, z=None: ((np.asarray(x) + 180.0) % 360.0 - 180.0, y), basin
                )
            minx, miny, maxx, maxy = lon_target_basin.bounds
            lat_indices = np.flatnonzero((lat >= miny - lat_step / 2) & (lat <= maxy + lat_step / 2))
            lon_indices = np.flatnonzero((lon >= minx - lon_step / 2) & (lon <= maxx + lon_step / 2))
            candidate_count = int(lat_indices.size * lon_indices.size)
            if candidate_count == 0:
                raise GpmImergBasinAggregationError("Basin does not intersect the IMERG grid.")
            if candidate_count > maximum_candidate_cells:
                raise GpmImergBasinAggregationError("Basin intersects too many IMERG cells; split the request.")

            precip_ds = grid["precipitation"]
            error_ds = grid["randomError"]
            quality_ds = grid["precipitationQualityIndex"]
            for dataset in (precip_ds, error_ds):
                units = _decode(dataset.attrs.get("units", "")).strip().lower().replace(" ", "")
                if units not in {"mm/hr", "mm/hour", "mmh-1", "mmhr-1"}:
                    raise GpmImergBasinAggregationError(
                        f"{dataset.name} must declare precipitation-rate units in mm/hr."
                    )

            total_area_weight = 0.0
            valid_area_weight = 0.0
            weighted_rate = 0.0
            weighted_error = 0.0
            error_area_weight = 0.0
            weighted_quality = 0.0
            quality_area_weight = 0.0
            valid_cells = 0
            missing_cells = 0
            for lat_index in lat_indices:
                latitude = float(lat[lat_index])
                for lon_index in lon_indices:
                    longitude = float(lon[lon_index])
                    cell = box(
                        longitude - lon_step / 2,
                        latitude - lat_step / 2,
                        longitude + lon_step / 2,
                        latitude + lat_step / 2,
                    )
                    intersection_area = float(cell.intersection(lon_target_basin).area)
                    # Ignore numerical slivers where polygon and cell only share
                    # a nominal boundary; they are not meaningful area coverage.
                    if intersection_area <= 1e-12:
                        continue
                    area_weight = intersection_area * math.cos(math.radians(latitude))
                    if area_weight <= 0:
                        continue
                    total_area_weight += area_weight
                    rate = _read_value(
                        precip_ds, _grid_index(precip_ds, int(lat_index), int(lon_index))
                    )
                    error = _read_value(
                        error_ds, _grid_index(error_ds, int(lat_index), int(lon_index))
                    )
                    quality = _read_value(
                        quality_ds, _grid_index(quality_ds, int(lat_index), int(lon_index))
                    )
                    if rate is None or not 0 <= rate <= 1000:
                        missing_cells += 1
                        continue
                    if error is not None and (error < 0 or error > 1000):
                        error = None
                    valid_cells += 1
                    valid_area_weight += area_weight
                    weighted_rate += rate * area_weight
                    if error is not None:
                        weighted_error += error * area_weight
                        error_area_weight += area_weight
                    if quality is not None and math.isfinite(quality):
                        weighted_quality += quality * area_weight
                        quality_area_weight += area_weight

            bounds = np.asarray(grid["time_bnds"][:]).reshape(-1)
            if bounds.size != 2 or not np.isfinite(bounds.astype(np.float64)).all():
                raise GpmImergBasinAggregationError("IMERG time bounds are missing or invalid.")
            time_units = _decode(grid["time_bnds"].attrs.get("units", ""))
            if not time_units.startswith("seconds since 1980-01-06"):
                raise GpmImergBasinAggregationError("IMERG time-bounds epoch is unexpected.")
            interval_start = EPOCH + timedelta(seconds=float(bounds[0]))
            interval_end = EPOCH + timedelta(seconds=float(bounds[1]))
            if (interval_end - interval_start).total_seconds() != 1800:
                raise GpmImergBasinAggregationError("IMERG granule does not represent exactly 30 minutes.")
    except GpmImergBasinAggregationError:
        raise
    except GpmImergHalfHourlyError as exc:
        raise GpmImergBasinAggregationError(str(exc)) from exc
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise GpmImergBasinAggregationError(
            f"IMERG basin HDF5 parsing or grid aggregation failed: {type(exc).__name__}."
        ) from exc

    if total_area_weight <= 0 or valid_area_weight <= 0:
        return {
            "status": "NO_VALID_AREAL_RAINFALL",
            "catchment_id": catchment_id.strip(),
            "spatial_support": "CATCHMENT_AREAL_MEAN",
            "precipitation_rate_mm_h": None,
            "precipitation_mm_30min": None,
            "valid_area_fraction": 0.0,
            "valid_cell_count": valid_cells,
            "missing_cell_count": missing_cells,
            "interval_start_utc": interval_start.isoformat(),
            "interval_end_utc": interval_end.isoformat(),
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
        }
    coverage = valid_area_weight / total_area_weight
    mean_rate = weighted_rate / valid_area_weight
    return {
        "status": "AVAILABLE" if coverage >= 0.999 else "PARTIAL_AREAL_COVERAGE",
        "catchment_id": catchment_id.strip(),
        "spatial_support": "CATCHMENT_AREAL_MEAN",
        "precipitation_rate_mm_h": mean_rate,
        "precipitation_mm_30min": mean_rate * 0.5,
        "random_error_area_weighted_mean_mm_h": (
            weighted_error / error_area_weight if error_area_weight > 0 else None
        ),
        "quality_index_area_weighted_mean": (
            weighted_quality / quality_area_weight if quality_area_weight > 0 else None
        ),
        "valid_area_fraction": min(1.0, max(0.0, coverage)),
        "valid_cell_count": valid_cells,
        "missing_cell_count": missing_cells,
        "candidate_grid_cell_count": candidate_count,
        "interval_start_utc": interval_start.isoformat(),
        "interval_end_utc": interval_end.isoformat(),
        "aggregation_method": "CELL_POLYGON_INTERSECTION_AREA_WEIGHTED_WITH_COS_LAT_CORRECTION",
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "limitations": [
            "IMERG is a satellite retrieval/model estimate, not a local rain-gauge observation.",
            "Area weighting uses 0.1-degree cell intersections and cos(latitude) area correction.",
            "No missing cell is replaced by zero; valid-area coverage is reported explicitly.",
            "This is basin-average rainfall, not runoff, discharge, flood depth or flood probability.",
        ],
    }



def fetch_gpm_imerg_basin_half_hourly(
    basin_geometry: dict,
    *,
    catchment_id: str,
    target_start: datetime,
    run_type: str = "FINAL",
    max_lag_hours: float = 0.0,
    earthdata_token: str | None = None,
    session=None,
) -> dict:
    """Discover, download and aggregate one IMERG granule over a basin polygon."""
    if not isinstance(target_start, datetime) or target_start.tzinfo is None:
        raise GpmImergBasinAggregationError("target_start must be a timezone-aware datetime.")
    start = target_start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    if start.minute not in (0, 30):
        raise GpmImergBasinAggregationError("target_start must align to a UTC half-hour boundary.")
    if isinstance(max_lag_hours, bool) or not isinstance(max_lag_hours, (int, float)) or not math.isfinite(float(max_lag_hours)) or not 0 <= float(max_lag_hours) <= 48:
        raise GpmImergBasinAggregationError("max_lag_hours must be between 0 and 48.")
    normalized_run = str(run_type).strip().upper()
    if normalized_run not in RUN_PRODUCTS:
        raise GpmImergBasinAggregationError("run_type must be EARLY, LATE or FINAL.")
    product = RUN_PRODUCTS[normalized_run]
    token = earthdata_token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(token, str) or len(token.strip()) < 20:
        raise GpmImergBasinAggregationError("NASA_EARTHDATA_TOKEN_REQUIRED")
    try:
        basin = shape(basin_geometry)
    except Exception as exc:
        raise GpmImergBasinAggregationError("basin_geometry is invalid GeoJSON.") from exc
    if basin.geom_type not in {"Polygon", "MultiPolygon"} or basin.is_empty or not basin.is_valid:
        raise GpmImergBasinAggregationError("A valid Polygon or MultiPolygon is required.")
    west, south, east, north = basin.bounds
    search_start = start - timedelta(hours=float(max_lag_hours))
    end = start + timedelta(minutes=30)
    params = {
        "short_name": product["short_name"],
        "version": VERSION,
        "temporal": search_start.strftime("%Y-%m-%dT%H:%M:%SZ") + "," + end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # A polygon already has non-zero area; use its exact bbox rather than
        # broadening the CMR query beyond the catchment evidence footprint.
        "bounding_box": f"{west},{south},{east},{north}",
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
        raise GpmImergBasinAggregationError(
            f"NASA CMR basin IMERG search failed ({type(exc).__name__})."
        ) from exc
    entries = body.get("feed", {}).get("entry") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        raise GpmImergBasinAggregationError("NASA CMR response has no granule entry list.")
    selected = None
    time_matched_entries = 0
    data_links_seen = 0
    allowed_data_links = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            entry_start = datetime.fromisoformat(
                entry["time_start"].replace("Z", "+00:00")
            ).astimezone(timezone.utc)
        except (KeyError, AttributeError, ValueError):
            continue
        if entry_start > start or entry_start < search_start:
            continue
        time_matched_entries += 1
        for link in entry.get("links", []):
            if not isinstance(link, dict) or "data#" not in str(link.get("rel", "")):
                continue
            data_links_seen += 1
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
                allowed_data_links += 1
                selected = (entry, href)
                break
        if selected:
            break
    if not selected:
        raise GpmImergBasinAggregationError(
            f"No accessible {product['short_name']} V07 basin granule found in the permitted time window "
            f"(CMR entries={len(entries)}, time-matched={time_matched_entries}, "
            f"data-links={data_links_seen}, allowed-links={allowed_data_links})."
        )
    entry, data_url = selected
    granule_id = str(entry.get("producer_granule_id") or entry.get("title") or "")
    expected_prefix = {"EARLY": "3B-HHR-E.", "LATE": "3B-HHR-L.", "FINAL": "3B-HHR."}[normalized_run]
    if not granule_id.startswith(expected_prefix):
        raise GpmImergBasinAggregationError("CMR returned a granule inconsistent with the requested run type.")
    try:
        response = request_with_retries(
            http, "GET", data_url, timeout=(20, 180),
            headers={"Authorization": f"Bearer {token.strip()}", "Accept": "application/x-hdf5"},
            stream=True,
        )
        response.raise_for_status()
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise GpmImergBasinAggregationError("IMERG half-hourly granule exceeds the download limit.")
            chunks.append(chunk)
        content = b"".join(chunks)
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise GpmImergBasinAggregationError("NASA_EARTHDATA_TOKEN_REJECTED_OR_NOT_AUTHORIZED") from exc
        status_detail = f", HTTP {status}" if status is not None else ""
        raise GpmImergBasinAggregationError(
            f"IMERG basin granule download failed ({type(exc).__name__}{status_detail})."
        ) from exc
    evidence = aggregate_imerg_basin_half_hourly(
        content, basin_geometry, catchment_id=catchment_id
    )
    actual_start = datetime.fromisoformat(
        evidence["interval_start_utc"].replace("Z", "+00:00")
    ).astimezone(timezone.utc)
    staleness_seconds = (start - actual_start).total_seconds()
    if staleness_seconds < 0 or staleness_seconds > float(max_lag_hours) * 3600:
        raise GpmImergBasinAggregationError("Downloaded IMERG granule is outside the permitted lag window.")
    return {
        "source_id": product["source_id"],
        "product_id": product["short_name"],
        "provider": "NASA GES DISC / GPM",
        "dataset": product["dataset"],
        "version": "07B",
        "doi": product["doi"],
        "run_type": normalized_run,
        "granule_id": entry.get("producer_granule_id") or entry.get("title") or "UNKNOWN",
        "requested_interval_start_utc": start.isoformat().replace("+00:00", "Z"),
        "actual_interval_start_utc": evidence["interval_start_utc"],
        "staleness_seconds": int(staleness_seconds),
        "max_lag_hours": float(max_lag_hours),
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "spatial_support": "CATCHMENT_AREAL_MEAN",
        "catchment_id": catchment_id,
        "evidence": evidence,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_flood_warning_allowed": False,
    }
