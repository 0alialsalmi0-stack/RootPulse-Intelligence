"""Area-weighted GPM IMERG half-hourly precipitation aggregation over a basin."""
from __future__ import annotations

import io
import math
from datetime import timedelta

import h5py
import numpy as np
from shapely.geometry import box, shape
from shapely.ops import transform as shapely_transform

from gpm_imerg_half_hourly import (
    EPOCH,
    GpmImergHalfHourlyError,
    _decode,
    _grid_index,
    _read_value,
)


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
    except GpmImergHalfHourlyError as exc:
        raise GpmImergBasinAggregationError(str(exc)) from exc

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
        "status": "AVAILABLE" if coverage >= 0.95 else "PARTIAL_AREAL_COVERAGE",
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
