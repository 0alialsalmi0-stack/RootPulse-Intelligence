"""Polygon-scale terrain metrics from a trusted, georeferenced DEM.

The caller is responsible for retrieving an openly licensed DEM and passing a
backend-controlled local raster path. This module never downloads arbitrary
URLs or accepts client-controlled filesystem paths through the public API.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.mask import mask
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from shapely.geometry import shape, mapping, box


class TerrainAnalysisError(ValueError):
    """Raised when DEM metadata, geometry, or spatial support is invalid."""


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TerrainAnalysisError(f"{label} must be a non-empty string.")
    return value.strip()


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise TerrainAnalysisError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise TerrainAnalysisError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise TerrainAnalysisError(f"{label} must be finite.")
    return result


def _source_metadata(value: dict) -> dict:
    if not isinstance(value, dict):
        raise TerrainAnalysisError("source_metadata must be an object.")
    return {
        "source_id": _text(value.get("source_id"), "source_metadata.source_id"),
        "dataset": _text(value.get("dataset"), "source_metadata.dataset"),
        "version": _text(value.get("version"), "source_metadata.version"),
        "citation": _text(value.get("citation"), "source_metadata.citation"),
        "vertical_datum": _text(
            value.get("vertical_datum"), "source_metadata.vertical_datum"
        ),
        "license_or_terms": _text(
            value.get("license_or_terms"), "source_metadata.license_or_terms"
        ),
    }


def _pixel_spacing_m(dataset, center_latitude: float) -> tuple[float, float]:
    transform = dataset.transform
    if not math.isclose(transform.b, 0.0, abs_tol=1e-12) or not math.isclose(
        transform.d, 0.0, abs_tol=1e-12
    ):
        raise TerrainAnalysisError("Rotated or sheared DEM grids are not supported.")
    x_spacing = abs(float(transform.a))
    y_spacing = abs(float(transform.e))
    if x_spacing <= 0 or y_spacing <= 0:
        raise TerrainAnalysisError("DEM pixel spacing must be positive.")
    if dataset.crs.is_geographic:
        x_m = x_spacing * 111320.0 * math.cos(math.radians(center_latitude))
        y_m = y_spacing * 110574.0
    else:
        try:
            unit_name, conversion_factor = dataset.crs.linear_units_factor
            factor = float(conversion_factor)
        except (AttributeError, TypeError, ValueError) as exc:
            raise TerrainAnalysisError(
                "DEM CRS linear units cannot be converted to metres."
            ) from exc
        if not unit_name or not math.isfinite(factor) or factor <= 0:
            raise TerrainAnalysisError("DEM CRS linear units cannot be converted to metres.")
        x_m = x_spacing * factor
        y_m = y_spacing * factor
    if not all(math.isfinite(v) and v > 0 for v in (x_m, y_m)):
        raise TerrainAnalysisError("DEM pixel spacing in metres is invalid.")
    return x_m, y_m


def analyze_dem_polygon(
    dem_path: str | Path,
    geometry_wgs84: dict,
    source_metadata: dict,
) -> dict:
    """Summarize elevation and local slope within a farmer-confirmed polygon."""
    source = _source_metadata(source_metadata)
    if not isinstance(geometry_wgs84, dict):
        raise TerrainAnalysisError("geometry_wgs84 must be a GeoJSON Polygon or MultiPolygon.")
    try:
        polygon = shape(geometry_wgs84)
    except Exception as exc:
        raise TerrainAnalysisError("Farm geometry is not valid GeoJSON.") from exc
    if polygon.geom_type not in {"Polygon", "MultiPolygon"} or polygon.is_empty:
        raise TerrainAnalysisError("Farm geometry must be a non-empty Polygon or MultiPolygon.")
    if not polygon.is_valid or polygon.area <= 0:
        raise TerrainAnalysisError("Farm geometry must be topologically valid and non-zero.")
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180
            and -90 <= min_lat <= 90 and -90 <= max_lat <= 90):
        raise TerrainAnalysisError("Farm geometry coordinates must be WGS84 longitude/latitude.")

    path = Path(dem_path)
    if not path.is_file():
        raise TerrainAnalysisError("DEM raster file does not exist on the backend.")
    try:
        with rasterio.open(path) as dataset:
            if dataset.count != 1:
                raise TerrainAnalysisError("DEM must contain exactly one elevation band.")
            if dataset.crs is None:
                raise TerrainAnalysisError("DEM CRS metadata is required.")
            unit = (dataset.units[0] if dataset.units else None) or (
                dataset.tags(1).get("UNITTYPE")
                or dataset.tags(1).get("units")
            )
            if not isinstance(unit, str) or unit.strip().lower() not in {
                "m", "meter", "meters", "metre", "metres"
            }:
                raise TerrainAnalysisError(
                    "DEM vertical units must be explicitly declared in metres."
                )
            raster_geometry = transform_geom(
                "EPSG:4326", dataset.crs, mapping(polygon), precision=8
            )
            polygon_in_raster_crs = shape(raster_geometry)
            raster_footprint = box(*dataset.bounds)
            intersection_area = polygon_in_raster_crs.intersection(raster_footprint).area
            geometry_coverage_fraction = (
                intersection_area / polygon_in_raster_crs.area
                if polygon_in_raster_crs.area > 0 else 0.0
            )
            geometry_coverage_fraction = min(1.0, max(0.0, geometry_coverage_fraction))
            clipped, clipped_transform = mask(
                dataset, [raster_geometry], crop=True, filled=False
            )
            elevation_masked = clipped[0]
            elevation = np.asarray(elevation_masked.filled(np.nan), dtype=np.float64)
            inside_mask = geometry_mask(
                [raster_geometry],
                out_shape=elevation.shape,
                transform=clipped_transform,
                invert=True,
                all_touched=False,
            )
            nodata_mask = np.ma.getmaskarray(elevation_masked)
            valid_mask = inside_mask & ~nodata_mask & np.isfinite(elevation)
            valid_count = int(np.count_nonzero(valid_mask))
            inside_count = int(np.count_nonzero(inside_mask))
            center_latitude = float(polygon.centroid.y)
            x_spacing_m, y_spacing_m = _pixel_spacing_m(dataset, center_latitude)
            resolution_m = max(x_spacing_m, y_spacing_m)
            base_metadata = {
                "source": source,
                "evidence_class": "REMOTE_SENSING_ESTIMATE",
                "geometry_type": polygon.geom_type,
                "horizontal_crs": dataset.crs.to_string(),
                "vertical_unit": "m",
                "vertical_datum": source["vertical_datum"],
                "nominal_pixel_spacing_m": {
                    "x": round(x_spacing_m, 3),
                    "y": round(y_spacing_m, 3),
                },
                "nominal_spatial_resolution_m": round(resolution_m, 3),
                "geometry_coverage_fraction": round(geometry_coverage_fraction, 6),
                "pixel_spacing_method": (
                    "LOCAL_GEOGRAPHIC_APPROXIMATION_AT_POLYGON_CENTROID"
                    if dataset.crs.is_geographic
                    else "PROJECTED_CRS_AXIS_UNIT_CONVERSION"
                ),
            }
            if valid_count < 9 or inside_count < 9 or min(elevation.shape) < 3:
                return {
                    **base_metadata,
                    "status": "INSUFFICIENT_SPATIAL_SUPPORT",
                    "valid_pixel_count": valid_count,
                    "inside_pixel_count": inside_count,
                    "valid_pixel_fraction": (
                        valid_count / inside_count if inside_count else 0.0
                    ),
                    "operational_recommendation_allowed": False,
                    "reason": "At least nine valid DEM pixels are required for polygon terrain metrics.",
                }
            dz_dy, dz_dx = np.gradient(elevation, y_spacing_m, x_spacing_m)
            slope_radians = np.arctan(np.sqrt(dz_dx ** 2 + dz_dy ** 2))
            slope_degrees = np.degrees(slope_radians)
            slope_percent = np.tan(slope_radians) * 100.0
            slope_valid = valid_mask & np.isfinite(slope_degrees) & np.isfinite(slope_percent)
            slope_count = int(np.count_nonzero(slope_valid))
            if slope_count < 9:
                return {
                    **base_metadata,
                    "status": "INSUFFICIENT_SPATIAL_SUPPORT",
                    "valid_pixel_count": valid_count,
                    "slope_valid_pixel_count": slope_count,
                    "inside_pixel_count": inside_count,
                    "valid_pixel_fraction": valid_count / inside_count,
                    "operational_recommendation_allowed": False,
                    "reason": "Fewer than nine valid neighbouring pixels support slope estimation.",
                }
            elevation_values = elevation[valid_mask]
            slope_deg_values = slope_degrees[slope_valid]
            slope_pct_values = slope_percent[slope_valid]
            resolution_m = max(x_spacing_m, y_spacing_m)
            return {
                **base_metadata,
                "status": (
                    "AVAILABLE"
                    if valid_count / inside_count >= 0.8 and geometry_coverage_fraction >= 0.99
                    else "PARTIAL"
                ),
                "valid_pixel_count": valid_count,
                "slope_valid_pixel_count": slope_count,
                "inside_pixel_count": inside_count,
                "valid_pixel_fraction": round(valid_count / inside_count, 6),
                "elevation_m": {
                    "minimum": round(float(np.min(elevation_values)), 3),
                    "median": round(float(np.median(elevation_values)), 3),
                    "mean": round(float(np.mean(elevation_values)), 3),
                    "maximum": round(float(np.max(elevation_values)), 3),
                },
                "slope_degrees": {
                    "minimum": round(float(np.min(slope_deg_values)), 4),
                    "median": round(float(np.median(slope_deg_values)), 4),
                    "p90": round(float(np.percentile(slope_deg_values, 90)), 4),
                    "maximum": round(float(np.max(slope_deg_values)), 4),
                },
                "slope_percent": {
                    "median": round(float(np.median(slope_pct_values)), 4),
                    "p90": round(float(np.percentile(slope_pct_values, 90)), 4),
                    "maximum": round(float(np.max(slope_pct_values)), 4),
                },
                "terrain_interpretation": {
                    "slope_is_local_dem_gradient": True,
                    "flow_direction_calculated": False,
                    "flow_accumulation_calculated": False,
                    "catchment_delimited": False,
                    "flash_flood_risk_assessed": False,
                },
                "operational_recommendation_allowed": False,
                "limitations": [
                    "DEM elevation and slope are gridded terrain estimates, not a land survey.",
                    "A DEM cell may mix field edges, roads, channels and surrounding terrain.",
                    "DEM slope is not a measured irrigation-plot slope or a drainage survey.",
                    "No flow direction, flow accumulation, channel network or catchment response is calculated.",
                    "Terrain metrics alone cannot predict flash floods or authorize irrigation.",
                ],
            }
    except TerrainAnalysisError:
        raise
    except (OSError, rasterio.errors.RasterioError, ValueError) as exc:
        raise TerrainAnalysisError(f"Unable to read or analyze DEM raster: {exc}") from exc
