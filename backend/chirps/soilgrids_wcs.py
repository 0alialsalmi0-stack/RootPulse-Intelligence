"""SoilGrids 2.0 water-retention predictions through the official WCS.

The REST point API is not used. WCS requests retrieve the depth-specific
wv0033 (33 kPa) and wv1500 (1500 kPa) prediction quantiles. Results remain
model estimates with their native spatial support and are never promoted to
field measurements or operational irrigation inputs.
"""
from __future__ import annotations

import base64
import math

import numpy as np
import rasterio
import requests

from provider_resilience import cached_provider_call, request_with_retries
from rasterio.io import MemoryFile
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from shapely.geometry import shape


SOILGRIDS_WCS_URL = "https://maps.isric.org/mapserv"
SOILGRIDS_PROJECTED_CRS = "+proj=igh +lat_0=0 +lon_0=0 +datum=WGS84 +units=m +no_defs"
SOILGRIDS_PROJECTED_CRS_URI = "http://www.opengis.net/def/crs/EPSG/0/152160"
SOILGRIDS_OUTPUT_CRS_URI = "http://www.opengis.net/def/crs/EPSG/0/4326"
SOILGRIDS_MAPS = {
    "wv0033": "/map/wv0033.map",
    "wv1500": "/map/wv1500.map",
}
DEPTH_INTERVALS = (
    "0-5cm",
    "5-15cm",
    "15-30cm",
    "30-60cm",
    "60-100cm",
    "100-200cm",
)
PREDICTION_QUANTILES = ("Q0.05", "Q0.5", "Q0.95")
RAW_TO_VOLUMETRIC_FRACTION = 1000.0
MAX_COVERAGE_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BBOX_METERS = 100_000.0


class SoilGridsWcsError(RuntimeError):
    """Raised when SoilGrids WCS data cannot be retrieved or validated."""


def _validate_geometry(geometry: dict) -> tuple[dict, str]:
    if not isinstance(geometry, dict) or geometry.get("type") not in {
        "Point", "Polygon", "MultiPolygon"
    }:
        raise SoilGridsWcsError("Geometry must be a WGS84 Point, Polygon or MultiPolygon.")
    try:
        parsed = shape(geometry)
    except Exception as exc:
        raise SoilGridsWcsError("SoilGrids geometry is invalid.") from exc
    if parsed.is_empty or not parsed.is_valid:
        raise SoilGridsWcsError("SoilGrids geometry must be valid and non-empty.")
    west, south, east, north = parsed.bounds
    if west < -180 or east > 180 or south < -90 or north > 90:
        raise SoilGridsWcsError("SoilGrids geometry must use WGS84 longitude/latitude.")
    return geometry, parsed.geom_type


def _coverage_bbox_projected(geometry_wgs84: dict, geometry_type: str) -> tuple[float, ...]:
    projected = transform_geom(
        "EPSG:4326",
        SOILGRIDS_PROJECTED_CRS,
        geometry_wgs84,
        precision=3,
    )
    projected_shape = shape(projected)
    west, south, east, north = projected_shape.bounds
    padding = 1500.0 if geometry_type == "Point" else 1000.0
    bounds = (
        west - padding,
        south - padding,
        east + padding,
        north + padding,
    )
    if (
        bounds[2] - bounds[0] > MAX_REQUEST_BBOX_METERS
        or bounds[3] - bounds[1] > MAX_REQUEST_BBOX_METERS
    ):
        raise SoilGridsWcsError("Requested farm geometry exceeds the SoilGrids subset limit.")
    return tuple(float(round(value, 1)) for value in bounds)


def _fetch_coverage_bytes_uncached(
    mapfile: str,
    coverage_id: str,
    west: float,
    south: float,
    east: float,
    north: float,
) -> bytes:
    """Cache immutable SoilGrids raster subsets by exact coverage and extent."""
    url = SOILGRIDS_WCS_URL
    params = [
        ("map", mapfile),
        ("SERVICE", "WCS"),
        ("VERSION", "2.0.1"),
        ("REQUEST", "GetCoverage"),
        ("COVERAGEID", coverage_id),
        ("FORMAT", "GEOTIFF_INT16"),
        ("SUBSET", f"X({west},{east})"),
        ("SUBSET", f"Y({south},{north})"),
        ("SUBSETTINGCRS", SOILGRIDS_PROJECTED_CRS_URI),
        ("OUTPUTCRS", SOILGRIDS_OUTPUT_CRS_URI),
    ]
    try:
        response = request_with_retries(
            requests,
            "get",
            url,
            max_attempts=3,
            base_delay_seconds=0.5,
            max_delay_seconds=4.0,
            params=params,
            timeout=(15, 60),
            headers={
                "Accept": "image/tiff, application/octet-stream",
                "User-Agent": "RootPulse-Intelligence/1.0",
            },
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise SoilGridsWcsError(
            f"SoilGrids WCS request failed ({type(exc).__name__})."
        ) from exc

    content = response.content
    if not content or len(content) > MAX_COVERAGE_BYTES:
        raise SoilGridsWcsError("SoilGrids WCS returned an empty or oversized raster.")
    if content[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        raise SoilGridsWcsError("SoilGrids WCS response is not a GeoTIFF coverage.")
    return content


def _fetch_coverage_bytes(
    mapfile: str,
    coverage_id: str,
    west: float,
    south: float,
    east: float,
    north: float,
) -> bytes:
    """Cache validated immutable SoilGrids subsets by product, layer and exact extent.

    The provider cache stores base64 JSON text so the same payload can use the
    PostgreSQL JSONB backend when configured. The raw WCS response is validated
    as a GeoTIFF before the fetcher returns and therefore before it is cached.
    """
    cache_key = (
        "SOILGRIDS_2_WCS",
        mapfile,
        coverage_id,
        round(west, 1),
        round(south, 1),
        round(east, 1),
        round(north, 1),
    )
    encoded = cached_provider_call(
        "isric_soilgrids_2_wcs_coverage",
        cache_key,
        30 * 24 * 60 * 60,
        lambda: base64.b64encode(
            _fetch_coverage_bytes_uncached(
                mapfile, coverage_id, west, south, east, north
            )
        ).decode("ascii"),
    )
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise SoilGridsWcsError("Cached SoilGrids WCS payload is not valid base64.") from exc


def _sample_coverage(
    content: bytes,
    geometry_wgs84: dict,
    geometry_type: str,
) -> dict:
    try:
        with MemoryFile(content) as memory_file:
            with memory_file.open() as dataset:
                if dataset.count != 1 or dataset.crs is None:
                    raise SoilGridsWcsError("SoilGrids coverage has invalid raster metadata.")
                resolution_units = "degrees" if dataset.crs.is_geographic else "map_units"
                band_scale = float(dataset.scales[0]) if dataset.scales else 1.0
                band_offset = float(dataset.offsets[0]) if dataset.offsets else 0.0
                if not math.isfinite(band_scale) or band_scale <= 0:
                    raise SoilGridsWcsError("SoilGrids raster band scale must be finite and positive.")
                if not math.isfinite(band_offset):
                    raise SoilGridsWcsError("SoilGrids raster band offset must be finite.")
                band_units = dataset.units[0] if dataset.units else None
                raster_diagnostics = {
                    "raster_dtype": dataset.dtypes[0],
                    "raster_band_scale": band_scale,
                    "raster_band_offset": band_offset,
                    "raster_band_unit": band_units,
                    "raster_band_description": dataset.descriptions[0] if dataset.descriptions else None,
                    "raster_band_tags": dataset.tags(1),
                    "raster_dataset_tags": dataset.tags(),
                    "raw_value_min": None,
                    "raw_value_max": None,
                    "raw_value_mean": None,
                    "mapped_value_min": None,
                    "mapped_value_max": None,
                    "mapped_value_mean": None,
                }
                projected = transform_geom(
                    "EPSG:4326",
                    dataset.crs,
                    geometry_wgs84,
                    precision=3,
                )
                if geometry_type == "Point":
                    coordinates = projected["coordinates"]
                    sample = next(
                        dataset.sample([coordinates], indexes=1, masked=True),
                        None,
                    )
                    pixel_count = 1
                    method = "CONTAINING_PIXEL"
                    values = []
                    if sample is not None and not np.ma.is_masked(sample[0]):
                        raw = float(sample[0])
                        if math.isfinite(raw) and raw >= 0:
                            values = [raw]
                else:
                    raster = dataset.read(1, masked=True)
                    selected = geometry_mask(
                        [projected],
                        out_shape=(dataset.height, dataset.width),
                        transform=dataset.transform,
                        all_touched=False,
                        invert=True,
                    )
                    pixel_count = int(selected.sum())
                    valid_mask = selected & ~np.ma.getmaskarray(raster)
                    values = [
                        float(value)
                        for value in raster.data[valid_mask]
                        if math.isfinite(float(value)) and float(value) >= 0
                    ]
                    method = "PIXEL_CENTERS_INSIDE_POLYGON"
                    if not values:
                        centroid = shape(projected).centroid
                        sample = next(
                            dataset.sample(
                                [(centroid.x, centroid.y)],
                                indexes=1,
                                masked=True,
                            ),
                            None,
                        )
                        if sample is not None and not np.ma.is_masked(sample[0]):
                            raw = float(sample[0])
                            if math.isfinite(raw) and raw >= 0:
                                values = [raw]
                                method = "CENTROID_PIXEL_PROXY_NO_PIXEL_CENTERS"

                if values:
                    raster_diagnostics.update({
                        "raw_value_min": min(values),
                        "raw_value_max": max(values),
                        "raw_value_mean": sum(values) / len(values),
                    })
                if band_scale != 1.0 or band_offset != 0.0:
                    return {
                        **raster_diagnostics,
                        "status": "QUALITY_CONFLICTED",
                        "reason": "GEOTIFF_SCALE_OFFSET_SEMANTICS_UNVERIFIED",
                        "pixel_count": pixel_count,
                        "valid_pixel_count": len(values),
                        "value_m3_m3": None,
                        "spatial_min_m3_m3": None,
                        "spatial_max_m3_m3": None,
                        "sampling_method": method,
                        "raster_crs": dataset.crs.to_string(),
                        "raster_resolution": [
                            abs(float(dataset.transform.a)),
                            abs(float(dataset.transform.e)),
                        ],
                        "raster_resolution_units": resolution_units,
                        "raster_nodata": dataset.nodata,
                    }
                mapped_values = values
                if values:
                    raster_diagnostics.update({
                        "mapped_value_min": min(mapped_values),
                        "mapped_value_max": max(mapped_values),
                        "mapped_value_mean": sum(mapped_values) / len(mapped_values),
                    })

                if geometry_type != "Point" and method == "CENTROID_PIXEL_PROXY_NO_PIXEL_CENTERS":
                    # Retain the centroid sample for diagnostics, but never
                    # promote one pixel to a polygon statistic.
                    spatial_status = "PARTIAL_SPATIAL_SUPPORT"
                else:
                    spatial_status = "AVAILABLE"

                if not values:
                    return {
                        **raster_diagnostics,
                        "status": "NO_VALID_PIXELS",
                        "pixel_count": pixel_count,
                        "valid_pixel_count": 0,
                        "value_m3_m3": None,
                        "spatial_min_m3_m3": None,
                        "spatial_max_m3_m3": None,
                        "sampling_method": method,
                        "raster_crs": dataset.crs.to_string(),
                        "raster_resolution": [
                            abs(float(dataset.transform.a)),
                            abs(float(dataset.transform.e)),
                        ],
                        "raster_resolution_units": resolution_units,
                        "raster_nodata": dataset.nodata,
                    }

                converted = [
                    value / RAW_TO_VOLUMETRIC_FRACTION for value in mapped_values
                ]
                if any(not math.isfinite(value) or not 0 <= value <= 1 for value in converted):
                    raise SoilGridsWcsError("SoilGrids water content is outside 0..1 m3/m3.")

                context_mean = sum(converted) / len(converted)
                is_centroid_proxy = spatial_status == "PARTIAL_SPATIAL_SUPPORT"
                return {
                    **raster_diagnostics,
                    "status": spatial_status,
                    "reason": (
                        "CENTROID_PIXEL_IS_CONTEXT_ONLY_NOT_A_POLYGON_SUMMARY"
                        if is_centroid_proxy else None
                    ),
                    "pixel_count": pixel_count,
                    "valid_pixel_count": len(converted),
                    "value_m3_m3": None if is_centroid_proxy else context_mean,
                    "context_value_m3_m3": context_mean if is_centroid_proxy else None,
                    "spatial_min_m3_m3": None if is_centroid_proxy else min(converted),
                    "spatial_max_m3_m3": None if is_centroid_proxy else max(converted),
                    "sampling_method": method,
                    "raster_crs": dataset.crs.to_string(),
                    "raster_resolution": [
                        abs(float(dataset.transform.a)),
                        abs(float(dataset.transform.e)),
                    ],
                    "raster_resolution_units": resolution_units,
                    "raster_nodata": dataset.nodata,
                }
    except SoilGridsWcsError:
        raise
    except Exception as exc:
        raise SoilGridsWcsError(
            f"Unable to decode or summarize SoilGrids coverage ({type(exc).__name__})."
        ) from exc


def fetch_soilgrids_water_retention(geometry_wgs84: dict) -> dict:
    """Retrieve 90% prediction quantiles for water content at 33 and 1500 kPa.

    SoilGrids' native six depth intervals and three quantiles are retained.
    The 33 kPa and 1500 kPa products are hydraulic reference estimates, not
    measured field capacity/wilting point for the specific farm.
    """
    geometry, geometry_type = _validate_geometry(geometry_wgs84)
    west, south, east, north = _coverage_bbox_projected(geometry, geometry_type)
    properties = {
        "wv0033": {
            "label": "volumetric_water_content_at_33_kPa",
            "interpretation": "field_capacity_reference_at_33_kPa",
        },
        "wv1500": {
            "label": "volumetric_water_content_at_1500_kPa",
            "interpretation": "wilting_point_reference_at_1500_kPa",
        },
    }

    result = {}
    errors = []
    consecutive_failures = 0
    stop_after_provider_outage = False
    for property_code, property_meta in properties.items():
        depth_results = {}
        for depth in DEPTH_INTERVALS:
            quantile_results = {}
            for quantile in PREDICTION_QUANTILES:
                coverage_id = f"{property_code}_{depth}_{quantile}"
                if stop_after_provider_outage:
                    quantile_results[quantile] = {
                        "status": "UNAVAILABLE",
                        "value_m3_m3": None,
                        "reason": "SKIPPED_AFTER_CONSECUTIVE_WCS_FAILURES",
                    }
                    continue
                try:
                    content = _fetch_coverage_bytes(
                        SOILGRIDS_MAPS[property_code],
                        coverage_id,
                        west,
                        south,
                        east,
                        north,
                    )
                    quantile_results[quantile] = _sample_coverage(
                        content,
                        geometry,
                        geometry_type,
                    )
                    consecutive_failures = 0
                except SoilGridsWcsError as exc:
                    consecutive_failures += 1
                    errors.append({
                        "coverage_id": coverage_id,
                        "error_type": type(exc).__name__,
                        "detail": str(exc)[:200],
                    })
                    if consecutive_failures >= 3:
                        stop_after_provider_outage = True
                    quantile_results[quantile] = {
                        "status": "UNAVAILABLE",
                        "value_m3_m3": None,
                    }

            available = [
                quantile_results[key].get("value_m3_m3")
                for key in PREDICTION_QUANTILES
            ]
            has_quality_conflict = any(
                quantile_results[key].get("status") == "QUALITY_CONFLICTED"
                for key in PREDICTION_QUANTILES
            )
            has_spatial_proxy = any(
                quantile_results[key].get("status") == "PARTIAL_SPATIAL_SUPPORT"
                for key in PREDICTION_QUANTILES
            )
            if has_quality_conflict:
                # Preserve metadata conflicts explicitly and prevent this
                # depth from entering the soil-capacity calculation.
                depth_status = "QUALITY_CONFLICTED"
            elif has_spatial_proxy:
                depth_status = "PARTIAL"
            elif all(value is not None for value in available):
                ordered = available[0] <= available[1] <= available[2]
                depth_status = "AVAILABLE" if ordered else "INVALID_QUANTILE_ORDER"
            elif any(value is not None for value in available):
                depth_status = "PARTIAL"
            else:
                depth_status = "UNAVAILABLE"
            if depth_status == "INVALID_QUANTILE_ORDER":
                for key in PREDICTION_QUANTILES:
                    quantile_results[key]["status"] = "INVALID_QUANTILE_ORDER"
                    quantile_results[key]["value_m3_m3"] = None

            depth_results[depth] = {
                "status": depth_status,
                "quantiles": quantile_results,
            }
        result[property_code] = {
            **property_meta,
            "units": "m3/m3",
            "depth_intervals": depth_results,
        }

    hydraulic_consistency = {}
    for depth in DEPTH_INTERVALS:
        fc_median = (
            result["wv0033"]["depth_intervals"][depth]["quantiles"]["Q0.5"].get("value_m3_m3")
        )
        wp_median = (
            result["wv1500"]["depth_intervals"][depth]["quantiles"]["Q0.5"].get("value_m3_m3")
        )
        if fc_median is None or wp_median is None:
            consistency_status = "INCOMPLETE"
        elif fc_median > wp_median:
            consistency_status = "CONSISTENT_WV0033_ABOVE_WV1500"
        else:
            consistency_status = "PHYSICALLY_INCONSISTENT"
        hydraulic_consistency[depth] = {
            "status": consistency_status,
            "wv0033_q50_m3_m3": fc_median,
            "wv1500_q50_m3_m3": wp_median,
        }

    successful_layers = sum(
        1
        for property_result in result.values()
        for depth_result in property_result["depth_intervals"].values()
        for quantile_result in depth_result["quantiles"].values()
        if quantile_result.get("status") == "AVAILABLE"
    )
    quality_conflict_coverages = sum(
        1
        for property_result in result.values()
        for depth_result in property_result["depth_intervals"].values()
        for quantile_result in depth_result["quantiles"].values()
        if quantile_result.get("status") == "QUALITY_CONFLICTED"
    )
    partial_spatial_support_coverages = sum(
        1
        for property_result in result.values()
        for depth_result in property_result["depth_intervals"].values()
        for quantile_result in depth_result["quantiles"].values()
        if quantile_result.get("status") == "PARTIAL_SPATIAL_SUPPORT"
    )
    if (
        successful_layers == 0
        and quality_conflict_coverages == 0
        and partial_spatial_support_coverages == 0
    ):
        raise SoilGridsWcsError("No SoilGrids water-retention coverages were available.")

    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "provider": "ISRIC World Soil Information",
        "dataset": "SoilGrids 2.0 water-retention predictions",
        "dataset_version": "2.0",
        "evidence_class": "MODEL_ESTIMATE",
        "spatial_resolution": "Read from each returned GeoTIFF; SoilGrids water-retention grids may differ from 250 m texture layers",
        "geometry_type": geometry_type,
        "requested_geometry_wgs84": geometry,
        "projected_subset_bounds_m": {
            "west": west, "south": south, "east": east, "north": north,
        },
        "properties": result,
        "hydraulic_consistency_by_depth": hydraulic_consistency,
        "successful_coverage_count": successful_layers,
        "quality_conflict_coverage_count": quality_conflict_coverages,
        "partial_spatial_support_coverage_count": partial_spatial_support_coverages,
        "expected_coverage_count": (
            len(properties) * len(DEPTH_INTERVALS) * len(PREDICTION_QUANTILES)
        ),
        "coverage_errors": errors,
        "license": "CC BY 4.0",
        "attribution": "ISRIC World Soil Information, SoilGrids 2.0",
        "data_access": "OGC Web Coverage Service 2.0.1",
        "rest_api_used": False,
        "temporal_support": "Static modelled soil-property maps",
        "scientific_limitations": [
            "Predicted soil water retention is not a field or laboratory measurement.",
            "33 kPa water content is a reference proxy for field capacity; 1500 kPa is a reference proxy for permanent wilting point.",
            "Prediction quantiles are retained separately and must not be treated as independent joint probability samples.",
            "Water-retention map spatial resolution is read from the returned raster and must not be assumed to match the 250 m texture maps.",
            "No root-zone TAW, depletion, effective rainfall or irrigation instruction is calculated here.",
        ],
        "operational_recommendation_allowed": False,
    }
