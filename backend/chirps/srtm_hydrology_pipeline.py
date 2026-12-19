"""End-to-end SRTM -> projected DEM -> D8 catchment processing pipeline."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import rasterio

from hydrology_analysis import analyze_hydrology_dem
from srtm_dem_client import build_projected_dem_mosaic, download_srtm_tiles


class SrtmHydrologyPipelineError(RuntimeError):
    """Raised when an end-to-end DEM hydrology workflow cannot be completed."""


def run_srtm_catchment_pipeline(
    *,
    analysis_bbox_wgs84: tuple[float, float, float, float],
    outlet_wgs84: tuple[float, float],
    target_crs: str,
    channel_threshold_km2: float,
    output_dir: str | Path,
    max_snap_distance_m: float = 300.0,
    earthdata_token: str | None = None,
) -> dict[str, Any]:
    """Download, clip, project, route and persist a complete topographic basin.

    The bbox must include the complete upstream catchment. The outlet is an
    analyst-confirmed pour point. No flood probability or hydraulic warning is
    returned by this terrain-only pipeline.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    cache_dir = output / "srtm_tiles"
    try:
        download = download_srtm_tiles(
            analysis_bbox_wgs84, cache_dir, token=earthdata_token
        )
        tile_paths = [tile["local_path"] for tile in download["tiles"]]
        dem_path = output / "srtm_catchment_projected.tif"
        mosaic = build_projected_dem_mosaic(
            tile_paths,
            dem_path,
            target_crs=target_crs,
            resolution_m=30.0,
            clip_bbox_wgs84=analysis_bbox_wgs84,
        )
        analysis = analyze_hydrology_dem(
            dem_path,
            channel_threshold_km2=channel_threshold_km2,
            outlet_wgs84=outlet_wgs84,
            max_snap_distance_m=max_snap_distance_m,
        )
        arrays = analysis.pop("_arrays")
        raster_paths = {}
        raster_specs = {
            "filled_elevation_m": ("filled_elevation", "float32", -9999.0),
            "flow_direction_d8": ("flow_direction", "uint8", 0),
            "flow_accumulation_cells": ("flow_accumulation_cells", "float32", -9999.0),
            "contributing_area_km2": ("contributing_area_km2", "float32", -9999.0),
            "channel_mask": ("channel_mask", "uint8", 255),
            "slope_drop_per_m": ("slope_drop_per_m", "float32", -9999.0),
        }
        with rasterio.open(dem_path) as source:
            profile = source.profile.copy()
        for filename, (array_key, dtype, nodata) in raster_specs.items():
            array = np.asarray(arrays[array_key])
            if array.ndim != 2:
                raise SrtmHydrologyPipelineError(f"{array_key} is not a two-dimensional raster.")
            if dtype.startswith("float"):
                output_array = array.astype(np.float32, copy=True)
                output_array[~np.isfinite(output_array)] = nodata
            else:
                output_array = array.astype(np.uint8, copy=True)
                if array_key == "channel_mask":
                    valid = np.isfinite(arrays["filled_elevation"])
                    output_array[~valid] = nodata
            raster_path = output / f"{filename}.tif"
            raster_profile = profile.copy()
            raster_profile.update(
                driver="GTiff", count=1, dtype=dtype, nodata=nodata,
                compress="deflate", tiled=True, blockxsize=256, blockysize=256,
            )
            with rasterio.open(raster_path, "w", **raster_profile) as target:
                target.write(output_array, 1)
                target.update_tags(
                    source_id="nasa_srtm_gl1_v003",
                    evidence_class="REMOTE_SENSING_ESTIMATE",
                    derivation="RootPulse D8 priority-flood hydrology",
                )
            raster_paths[filename] = str(raster_path)
        return {
            "status": "AVAILABLE",
            "download": {
                "source_id": download["source_id"],
                "product": download["product"],
                "tile_count": download["tile_count"],
                "requested_bbox_wgs84": download["requested_bbox_wgs84"],
            },
            "projected_dem": mosaic,
            "hydrology": analysis,
            "raster_outputs": raster_paths,
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
            "operational_recommendation_allowed": False,
        }
    except Exception as exc:
        if isinstance(exc, SrtmHydrologyPipelineError):
            raise
        raise SrtmHydrologyPipelineError(f"SRTM catchment pipeline failed: {exc}") from exc
