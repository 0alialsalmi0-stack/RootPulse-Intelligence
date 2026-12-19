"""Opt-in live WaPOR v3 farm-polygon acceptance and independent raster check.

Requires an explicitly supplied farm GeoJSON Polygon/MultiPolygon, mapset,
and dated raster code. No raster is silently selected. The independent check
re-reads the same COG directly with Rasterio and recomputes zonal statistics.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.mask import mask
from rasterio.warp import transform_geom
from shapely.geometry import box, shape

from wapor_v3_client import (
    WaPORClientError,
    WaPORMetadataError,
    WaPORUnavailableError,
    WaPORV3Client,
)


def _metadata_number(metadata: dict[str, Any], keys: tuple[str, ...]):
    for key in keys:
        value = metadata.get(key)
        if value is not None and value != "":
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise WaPORMetadataError(f"WaPOR metadata {key} is not numeric.") from exc
            if not math.isfinite(number):
                raise WaPORMetadataError(f"WaPOR metadata {key} is not finite.")
            return number
    return None


def _independent_rasterio_summary(raster, geometry: dict) -> dict:
    """Independent direct COG read; does not call WaPORV3Client.summary code."""
    polygon = shape(geometry)
    if polygon.is_empty or not polygon.is_valid or polygon.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("A valid farm Polygon or MultiPolygon is required.")

    vsi_path = f"/vsicurl/{raster.download_url}"
    try:
        with rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            GDAL_HTTP_MULTIRANGE="YES",
        ):
            with rasterio.open(vsi_path) as dataset:
                if dataset.count != 1 or dataset.crs is None:
                    raise WaPORMetadataError("COG must have one band and a valid CRS.")
                transformed = transform_geom(
                    "EPSG:4326", dataset.crs, geometry, precision=7
                )
                raster_polygon = shape(transformed)
                footprint = box(*dataset.bounds)
                area = raster_polygon.area
                if area <= 0:
                    raise ValueError("Farm polygon has no area in raster CRS.")
                coverage_fraction = raster_polygon.intersection(footprint).area / area

                data, out_transform = mask(
                    dataset,
                    [transformed],
                    crop=True,
                    all_touched=False,
                    filled=False,
                )
                if data.ndim != 3 or data.shape[0] != 1:
                    raise WaPORMetadataError("WaPOR COG must contain exactly one band.")

                metadata = dict(raster.metadata)
                band_tags = dataset.tags(1)
                scale = _metadata_number(
                    metadata, ("scale", "scaleFactor", "scale_factor")
                )
                if scale is None:
                    scale = _metadata_number(
                        band_tags, ("scale", "scale_factor", "SCALE")
                    )
                if scale is None and dataset.scales and float(dataset.scales[0]) != 1.0:
                    scale = float(dataset.scales[0])
                if scale is None:
                    if np.issubdtype(np.dtype(dataset.dtypes[0]), np.integer):
                        raise WaPORMetadataError(
                            "Integer WaPOR COG has no explicit scale factor."
                        )
                    scale = 1.0

                offset = _metadata_number(
                    metadata, ("offset", "addOffset", "add_offset")
                )
                if offset is None:
                    offset = _metadata_number(
                        band_tags, ("offset", "add_offset", "OFFSET")
                    )
                if offset is None and dataset.offsets and float(dataset.offsets[0]) != 0.0:
                    offset = float(dataset.offsets[0])
                if offset is None:
                    offset = 0.0
                if scale == 0.0:
                    raise WaPORMetadataError("WaPOR scale factor must be non-zero.")

                raw = np.ma.masked_invalid(
                    np.ma.asarray(data[0], dtype="float64")
                )
                physical = raw * scale + offset
                valid = np.asarray(physical.compressed(), dtype="float64")
                valid = valid[np.isfinite(valid)]
                inside = geometry_mask(
                    [transformed],
                    out_shape=physical.shape,
                    transform=out_transform,
                    invert=True,
                    all_touched=False,
                )
                total_pixels = int(np.count_nonzero(inside))
                if valid.size == 0 or total_pixels == 0:
                    raise WaPORUnavailableError(
                        "The selected dated WaPOR raster has no valid pixels inside the farm."
                    )

                unit = (
                    metadata.get("unit")
                    or metadata.get("units")
                    or metadata.get("unitOfMeasure")
                    or metadata.get("unit_of_measure")
                    or metadata.get("measureUnit")
                    or metadata.get("measure_unit")
                    or band_tags.get("unit")
                    or band_tags.get("units")
                    or band_tags.get("UNIT")
                    or band_tags.get("measureUnit")
                    or band_tags.get("measure_unit")
                    or (dataset.units[0] if dataset.units else None)
                )
                if not isinstance(unit, str) or not unit.strip():
                    raise WaPORMetadataError("WaPOR unit is missing.")
                if raster.mapset_code in {"L1-RSM-D", "L2-RSM-D"}:
                    caption = metadata.get("measureCaption")
                    if (
                        not isinstance(caption, str)
                        or "relative soil moisture" not in caption.lower()
                        or unit.strip().lower() not in {"%", "percent", "percentage"}
                    ):
                        raise WaPORMetadataError(
                            "WaPOR RSM metadata does not confirm relative soil moisture in percent."
                        )
                    if (
                        not np.all(np.isfinite(valid))
                        or np.any(valid < -1e-6)
                        or np.any(valid > 1.0 + 1e-6)
                    ):
                        raise WaPORMetadataError(
                            "Scaled WaPOR RSM values are not within the expected 0..1 fraction range."
                        )
                    # Independent implementation of the documented fraction
                    # (0..1) to percent (0..100) conversion.
                    valid = valid * 100.0
                    unit = "%"

                return {
                    "statistics": {
                        "mean": float(np.mean(valid)),
                        "median": float(np.median(valid)),
                        "minimum": float(np.min(valid)),
                        "maximum": float(np.max(valid)),
                    },
                    "valid_pixel_count": int(valid.size),
                    "pixels_inside_polygon": total_pixels,
                    "valid_pixel_fraction": float(valid.size / total_pixels),
                    "geometry_coverage_fraction": float(coverage_fraction),
                    "unit": unit.strip(),
                    "scale_factor": float(scale),
                    "scale_offset": float(offset),
                }
    except (rasterio.errors.RasterioError, OSError) as exc:
        raise WaPORUnavailableError(
            "Unable to independently read the selected WaPOR COG."
        ) from exc


def main() -> int:
    report_path = Path(
        os.getenv("ROOTPULSE_WAPOR_SMOKE_REPORT", "wapor_polygon_live_report.json")
    )
    report: dict[str, Any] = {
        "test": "RootPulse live WaPOR v3 farm-polygon acceptance",
        "provider": "FAO WaPOR v3",
        "status": "FAILED",
        "google_earth_engine_used": False,
    }

    try:
        raw_geometry = os.getenv("ROOTPULSE_WAPOR_AOI_GEOJSON", "").strip()
        mapset_code = os.getenv("ROOTPULSE_WAPOR_MAPSET_CODE", "").strip()
        raster_code = os.getenv("ROOTPULSE_WAPOR_RASTER_CODE", "").strip()
        select_latest = os.getenv("ROOTPULSE_WAPOR_SELECT_LATEST", "").strip().lower() == "true"
        if not raw_geometry or not mapset_code or (not raster_code and not select_latest):
            raise ValueError(
                "Set ROOTPULSE_WAPOR_AOI_GEOJSON and ROOTPULSE_WAPOR_MAPSET_CODE, "
                "plus either ROOTPULSE_WAPOR_RASTER_CODE or the explicit "
                "ROOTPULSE_WAPOR_SELECT_LATEST=true policy."
            )
        geometry = json.loads(raw_geometry)
        polygon = shape(geometry)
        if polygon.geom_type not in {"Polygon", "MultiPolygon"} or polygon.is_empty or not polygon.is_valid:
            raise ValueError("The supplied farm GeoJSON must be a valid Polygon or MultiPolygon.")

        client = WaPORV3Client(timeout_seconds=25, max_pages=20)
        selection_strategy = "EXPLICIT_RASTER_CODE"
        if select_latest:
            # The mapset is always explicit. Only the temporal member is
            # selected by a documented, deterministic latest-available rule.
            rasters = client.list_rasters(mapset_code)
            if not rasters:
                raise WaPORUnavailableError(
                    f"No public rasters are currently listed for {mapset_code}."
                )
            raster_code = rasters[-1].raster_code
            selection_strategy = "LATEST_AVAILABLE_IN_EXPLICIT_MAPSET"
        raster = client.select_raster(mapset_code, raster_code)
        if raster.raster_code != raster_code:
            raise WaPORUnavailableError("The client did not return the selected dated raster.")

        result = client.summarize_polygon(mapset_code, geometry, raster_code)
        independent = _independent_rasterio_summary(raster, geometry)

        compared = {}
        for key in ("mean", "median", "minimum", "maximum"):
            primary = result["statistics"][key]
            secondary = independent["statistics"][key]
            compared[key] = {
                "client": primary,
                "independent_rasterio": secondary,
                "matches": math.isclose(
                    primary, secondary, rel_tol=1e-7, abs_tol=1e-9
                ),
            }
        count_matches = (
            result["valid_pixel_count"] == independent["valid_pixel_count"]
            and result["pixels_inside_polygon"] == independent["pixels_inside_polygon"]
        )
        unit_matches = result["unit"] == independent["unit"]
        scale_matches = math.isclose(
            result["scale_factor"], independent["scale_factor"],
            rel_tol=0.0, abs_tol=1e-12,
        )
        offset_matches = math.isclose(
            result["scale_offset"], independent["scale_offset"],
            rel_tol=0.0, abs_tol=1e-12,
        )
        coverage_matches = math.isclose(
            result["geometry_coverage_fraction"],
            independent["geometry_coverage_fraction"],
            rel_tol=1e-7,
            abs_tol=1e-9,
        )
        if (
            not all(item["matches"] for item in compared.values())
            or not count_matches
            or not unit_matches
            or not scale_matches
            or not offset_matches
            or not coverage_matches
        ):
            raise AssertionError(
                "WaPOR client and independent Rasterio zonal statistics do not agree."
            )
        if not result.get("temporal_support"):
            raise WaPORMetadataError(
                "Selected WaPOR raster does not expose an explicit temporal support interval."
            )

        report.update({
            "status": (
                "PASSED"
                if result["quality_status"] == "SPATIAL_SUPPORT_AVAILABLE"
                else "FAILED_SPATIAL_SUPPORT"
            ),
            "selection": {
                "mapset_code": mapset_code,
                "raster_code": raster_code,
                "selection_strategy": selection_strategy,
                "temporal_support": result["temporal_support"],
            },
            "client_result": {
                "unit": result["unit"],
                "statistics": result["statistics"],
                "valid_pixel_count": result["valid_pixel_count"],
                "pixels_inside_polygon": result["pixels_inside_polygon"],
                "valid_pixel_fraction": result["valid_pixel_fraction"],
                "geometry_coverage_fraction": result["geometry_coverage_fraction"],
                "quality_status": result["quality_status"],
                "evidence_class": result["evidence_class"],
                "not_field_measurement": result["not_field_measurement"],
                "not_direct_root_zone_measurement": result["not_direct_root_zone_measurement"],
            },
            "independent_comparison": {
                "statistics": compared,
                "pixel_counts_match": count_matches,
                "unit_matches": unit_matches,
                "scale_factor_matches": scale_matches,
                "scale_offset_matches": offset_matches,
                "geometry_coverage_fraction_matches": coverage_matches,
            },
            "operational_recommendation_allowed": False,
            "scientific_note": (
                "WaPOR output is a remotely sensed/model-derived estimate. "
                "Relative soil moisture is not direct volumetric root-zone moisture. "
                "This acceptance test does not validate field accuracy or authorize irrigation."
            ),
        })
    except (
        WaPORClientError,
        WaPORMetadataError,
        WaPORUnavailableError,
        ValueError,
        AssertionError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)[:1000]

    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
