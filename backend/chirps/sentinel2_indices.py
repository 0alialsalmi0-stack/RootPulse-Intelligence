"""Quality-screened Sentinel-2 L2A index summaries.

Inputs must already be calibrated surface reflectance in 0..1.5 and aligned
to the same grid. SCL classes 4 (vegetation) and 5 (bare soil) are retained;
cloud, shadow, water, snow, saturated and unclassified pixels are excluded.
The output is a surface spectral indicator, not root-zone soil moisture.
"""
from __future__ import annotations

import math

import numpy as np


def calculate_sentinel2_indices(
    red_reflectance,
    nir_reflectance,
    swir1_reflectance,
    scene_classification,
    minimum_valid_pixels: int = 25,
) -> dict:
    arrays = [
        np.asarray(red_reflectance, dtype=float),
        np.asarray(nir_reflectance, dtype=float),
        np.asarray(swir1_reflectance, dtype=float),
        np.asarray(scene_classification),
    ]
    red, nir, swir, scl = arrays
    if not (red.shape == nir.shape == swir.shape == scl.shape):
        raise ValueError("B04, B08, B11 and SCL arrays must be co-registered and same shape.")
    if red.ndim != 2 or red.size == 0:
        raise ValueError("Sentinel-2 inputs must be non-empty 2D arrays.")
    if isinstance(minimum_valid_pixels, bool) or minimum_valid_pixels < 1:
        raise ValueError("minimum_valid_pixels must be a positive integer.")

    finite = np.isfinite(red) & np.isfinite(nir) & np.isfinite(swir)
    in_range = (
        (red >= 0) & (red <= 1.5)
        & (nir >= 0) & (nir <= 1.5)
        & (swir >= 0) & (swir <= 1.5)
    )
    # SCL 4=vegetation, 5=not-vegetated/bare soil. Other classes are
    # excluded, including cloud shadow, clouds, cirrus, snow and water.
    land_mask = np.isin(scl, [4, 5])
    valid = finite & in_range & land_mask
    valid_count = int(np.count_nonzero(valid))
    total_count = int(red.size)
    valid_fraction = valid_count / total_count

    if valid_count < minimum_valid_pixels:
        return {
            "status": "INSUFFICIENT_VALID_PIXELS",
            "valid_pixel_count": valid_count,
            "total_pixel_count": total_count,
            "valid_pixel_fraction": round(valid_fraction, 6),
            "ndvi_mean": None,
            "ndvi_median": None,
            "ndmi_mean": None,
            "ndmi_median": None,
            "quality": "INSUFFICIENT",
            "root_zone_soil_moisture_estimated": False,
            "operational_recommendation_allowed": False,
        }

    ndvi_denominator = nir[valid] + red[valid]
    ndmi_denominator = nir[valid] + swir[valid]
    valid_denominators = (
        (ndvi_denominator > 1e-8)
        & (ndmi_denominator > 1e-8)
    )
    if int(np.count_nonzero(valid_denominators)) < minimum_valid_pixels:
        raise ValueError("Too few valid reflectance denominators for index calculation.")

    ndvi = (nir[valid][valid_denominators] - red[valid][valid_denominators]) / ndvi_denominator[valid_denominators]
    ndmi = (nir[valid][valid_denominators] - swir[valid][valid_denominators]) / ndmi_denominator[valid_denominators]
    if not np.all(np.isfinite(ndvi)) or not np.all(np.isfinite(ndmi)):
        raise ValueError("Calculated Sentinel-2 indices contain non-finite values.")

    return {
        "status": "USABLE_SURFACE_INDICATORS",
        "valid_pixel_count": int(ndvi.size),
        "total_pixel_count": total_count,
        "valid_pixel_fraction": round(valid_fraction, 6),
        "ndvi_mean": round(float(np.mean(ndvi)), 6),
        "ndvi_median": round(float(np.median(ndvi)), 6),
        "ndmi_mean": round(float(np.mean(ndmi)), 6),
        "ndmi_median": round(float(np.median(ndmi)), 6),
        "quality": "SCREENED",
        "root_zone_soil_moisture_estimated": False,
        "operational_recommendation_allowed": False,
        "limitations": [
            "Reflectance must be atmospherically corrected, calibrated and co-registered before this function is called.",
            "B11 must be resampled to the B08 grid using a documented resampling method before calculation.",
            "SCL masking does not replace visual QA or parcel-level cloud-shadow inspection.",
            "NDMI is a canopy/surface spectral indicator and is not a direct measurement of root-zone water content.",
        ],
    }
