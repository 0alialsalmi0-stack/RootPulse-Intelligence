"""Conservative 2x2 equal-raster-grid summaries for Sentinel-2 parcel indicators.

Subregions are row/column blocks in the projected processing grid, not compass
quadrants or surveyed management zones. They are descriptive screening outputs
only; no crop-health, root-zone moisture, salinity or irrigation decision is
derived here.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np


LAYOUT = "EQUAL_PIXEL_GRID_2X2"
ORIENTATION = "PROJECTED_RASTER_ROW_COLUMN_NOT_COMPASS"


class Sentinel2SubregionError(ValueError):
    """Raised when rasters cannot be safely partitioned."""


def summarize_equal_grid_subregions(
    ndvi_grid: Any,
    ndmi_grid: Any,
    valid_mask: Any,
    inside_mask: Any | None = None,
    *,
    minimum_valid_pixels: int = 4,
) -> dict:
    """Summarize NDVI/NDMI medians for four equal-index grid blocks.

    Each block reports its dimensions, AOI pixel support, valid support and
    robust percentile range. No values are interpolated between blocks.
    """
    ndvi = np.asarray(ndvi_grid, dtype="float64")
    ndmi = np.asarray(ndmi_grid, dtype="float64")
    valid_input = np.asarray(valid_mask, dtype=bool)
    if ndvi.ndim != 2 or ndmi.shape != ndvi.shape or valid_input.shape != ndvi.shape:
        raise Sentinel2SubregionError("NDVI, NDMI and valid mask must share the same two-dimensional grid.")
    if isinstance(minimum_valid_pixels, bool) or not isinstance(minimum_valid_pixels, int) or minimum_valid_pixels < 1:
        raise Sentinel2SubregionError("minimum_valid_pixels must be a positive integer.")
    if inside_mask is None:
        inside = np.ones(ndvi.shape, dtype=bool)
    else:
        inside = np.asarray(inside_mask, dtype=bool)
        if inside.shape != ndvi.shape or inside.ndim != 2:
            raise Sentinel2SubregionError("Inside-AOI mask must match the raster grid.")

    height, width = ndvi.shape
    if height < 2 or width < 2:
        return {
            "status": "INSUFFICIENT_GRID_DIMENSIONS",
            "layout": LAYOUT,
            "orientation": ORIENTATION,
            "subregion_count": 0,
            "subregions": [],
            "interpolation_performed": False,
        }

    finite_and_bounded = (
        np.isfinite(ndvi) & np.isfinite(ndmi)
        & (ndvi >= -1.0) & (ndvi <= 1.0)
        & (ndmi >= -1.0) & (ndmi <= 1.0)
    )
    valid = valid_input & inside & finite_and_bounded
    row_edges = (0, height // 2, height)
    col_edges = (0, width // 2, width)
    summaries = []

    for row_index in range(2):
        for col_index in range(2):
            row_start, row_end = row_edges[row_index], row_edges[row_index + 1]
            col_start, col_end = col_edges[col_index], col_edges[col_index + 1]
            block_inside = inside[row_start:row_end, col_start:col_end]
            block_valid = valid[row_start:row_end, col_start:col_end]
            block_ndvi = ndvi[row_start:row_end, col_start:col_end][block_valid]
            block_ndmi = ndmi[row_start:row_end, col_start:col_end][block_valid]
            aoi_count = int(np.count_nonzero(block_inside))
            valid_count = int(block_ndvi.size)
            fraction = valid_count / aoi_count if aoi_count else 0.0
            status = (
                "USABLE_SUBREGION_INDICATORS"
                if valid_count >= minimum_valid_pixels
                else "INSUFFICIENT_VALID_PIXELS"
            )
            row = {
                "grid_cell_id": f"R{row_index + 1}C{col_index + 1}",
                "row_index": row_index,
                "column_index": col_index,
                "grid_height": row_end - row_start,
                "grid_width": col_end - col_start,
                "aoi_pixel_count": aoi_count,
                "valid_pixel_count": valid_count,
                "valid_pixel_fraction": round(fraction, 6),
                "minimum_valid_pixels": minimum_valid_pixels,
                "status": status,
                "ndvi_median": None,
                "ndvi_p10": None,
                "ndvi_p90": None,
                "ndmi_median": None,
                "ndmi_p10": None,
                "ndmi_p90": None,
                "spatial_interpolation_performed": False,
            }
            if status == "USABLE_SUBREGION_INDICATORS":
                row.update({
                    "ndvi_median": round(float(np.median(block_ndvi)), 6),
                    "ndvi_p10": round(float(np.percentile(block_ndvi, 10)), 6),
                    "ndvi_p90": round(float(np.percentile(block_ndvi, 90)), 6),
                    "ndmi_median": round(float(np.median(block_ndmi)), 6),
                    "ndmi_p10": round(float(np.percentile(block_ndmi, 10)), 6),
                    "ndmi_p90": round(float(np.percentile(block_ndmi, 90)), 6),
                })
            summaries.append(row)

    usable_count = sum(item["status"] == "USABLE_SUBREGION_INDICATORS" for item in summaries)
    return {
        "status": "SUBREGION_SCREENING_AVAILABLE" if usable_count else "INSUFFICIENT_SUBREGION_SUPPORT",
        "layout": LAYOUT,
        "orientation": ORIENTATION,
        "subregion_count": 4,
        "usable_subregion_count": usable_count,
        "subregions": summaries,
        "minimum_valid_pixels_per_subregion": minimum_valid_pixels,
        "evidence_class": "DERIVED_PRODUCT",
        "interpretation": (
            "Equal-index blocks of the projected raster grid; not surveyed management zones "
            "or compass quadrants. Values are descriptive surface indicators only."
        ),
        "interpolation_performed": False,
        "root_zone_moisture_inferred": False,
        "crop_stress_diagnosis": False,
        "irrigation_recommendation_allowed": False,
    }
