"""Fail-closed Sentinel-1 RTC backscatter summary.

This module deliberately does not calibrate raw GRD or perform terrain
correction. It accepts only externally processed RTC backscatter with
explicit sigma0/gamma0 calibration metadata. Raw GRD is rejected.
"""
from __future__ import annotations

import numpy as np


def summarize_sentinel1_rtc(
    vv_backscatter_db,
    vh_backscatter_db,
    incidence_angle_degrees,
    valid_mask,
    *,
    processing_level: str,
    calibration: str,
    terrain_corrected: bool,
) -> dict:
    if processing_level != "RTC":
        raise ValueError("Sentinel-1 input must be Radiometrically Terrain Corrected (RTC).")
    if calibration not in {"SIGMA0", "GAMMA0"}:
        raise ValueError("RTC calibration must be explicitly SIGMA0 or GAMMA0.")
    if terrain_corrected is not True:
        raise ValueError("Terrain correction must be explicitly confirmed.")
    vv = np.asarray(vv_backscatter_db, dtype=float)
    vh = np.asarray(vh_backscatter_db, dtype=float)
    incidence = np.asarray(incidence_angle_degrees, dtype=float)
    mask = np.asarray(valid_mask, dtype=bool)
    if not (vv.shape == vh.shape == incidence.shape == mask.shape):
        raise ValueError("VV, VH, incidence angle and mask arrays must have the same shape.")
    if vv.ndim != 2 or vv.size == 0:
        raise ValueError("Sentinel-1 inputs must be non-empty 2D arrays.")
    valid = (
        mask
        & np.isfinite(vv)
        & np.isfinite(vh)
        & np.isfinite(incidence)
        & (vv >= -50) & (vv <= 5)
        & (vh >= -60) & (vh <= 5)
        & (incidence >= 20) & (incidence <= 60)
    )
    count = int(np.count_nonzero(valid))
    if count < 25:
        return {
            "status": "INSUFFICIENT_VALID_PIXELS",
            "valid_pixel_count": count,
            "calibration": calibration,
            "processing_level": processing_level,
            "soil_moisture_estimated": False,
            "operational_recommendation_allowed": False,
        }
    ratio = vh[valid] - vv[valid]
    return {
        "status": "USABLE_RTC_BACKSCATTER_SUMMARY",
        "valid_pixel_count": count,
        "vv_median_db": round(float(np.median(vv[valid])), 4),
        "vh_median_db": round(float(np.median(vh[valid])), 4),
        "vh_minus_vv_median_db": round(float(np.median(ratio)), 4),
        "incidence_angle_median_degrees": round(float(np.median(incidence[valid])), 4),
        "calibration": calibration,
        "processing_level": processing_level,
        "soil_moisture_estimated": False,
        "operational_recommendation_allowed": False,
        "limitations": [
            "This summary does not calibrate or terrain-correct source GRD imagery.",
            "Backscatter depends on vegetation, roughness, geometry and soil conditions; it is not a direct soil-moisture measurement.",
            "Local validation and a documented retrieval model are required before agricultural interpretation.",
        ],
    }
