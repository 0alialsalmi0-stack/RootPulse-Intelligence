"""Crop-stage root-depth reference ranges derived from pinned AquaCrop defaults.

These are reference-model priors, not local measurements or calibrated crop
curves. The lower bound retains the minimum effective rooting depth while the
upper bound follows the well-watered AquaCrop root-expansion curve.
"""
from __future__ import annotations

import math
from typing import Any

AQUACROP_CROP_PARAMS_COMMIT = "0a80c7be932c855705dbbcdf0c7b8a5d673cc6fe"
AQUACROP_CROP_CLASS_COMMIT = "ce9a4d801fb1b9ee44addd8354e7da64c38791a3"
AQUACROP_ROOT_DEVELOPMENT_COMMIT = "d4d109d6fd0ca025307f3844df81024a892cd428"
AQUACROP_PROGRAM_PCT_ZMIN = 70.0

# Only unambiguous calendar-day crop matches are included. GDD, perennial,
# tree-crop, and unmatched crop variants are deliberately excluded.
CROP_ROOTING_REFERENCES = {
    "MAIZE_GRAIN": {
        "aquacrop_crop": "Maize",
        "emergence_days": 6.0,
        "maximum_rooting_days": 108.0,
        "z_min_m": 0.3,
        "z_max_m": 2.3,
        "shape_factor": 1.3,
    },
    "SORGHUM_GRAIN": {
        "aquacrop_crop": "Sorghum",
        "emergence_days": 13.0,
        "maximum_rooting_days": 96.0,
        "z_min_m": 0.3,
        "z_max_m": 1.8,
        "shape_factor": 1.3,
    },
    "WHEAT_SPRING": {
        "aquacrop_crop": "Wheat",
        "emergence_days": 13.0,
        "maximum_rooting_days": 93.0,
        "z_min_m": 0.3,
        "z_max_m": 1.5,
        "shape_factor": 1.5,
    },
    "POTATO": {
        "aquacrop_crop": "Potato",
        "emergence_days": 16.0,
        "maximum_rooting_days": 100.0,
        "z_min_m": 0.3,
        "z_max_m": 1.5,
        "shape_factor": 1.5,
    },
    "TOMATO": {
        "aquacrop_crop": "Tomato",
        "emergence_days": 4.0,
        "maximum_rooting_days": 55.0,
        "z_min_m": 0.3,
        "z_max_m": 1.0,
        "shape_factor": 1.5,
    },
}

ROOT_DEPTH_SOURCE_IDS = [
    f"AQUACROP_CROP_PARAMS_{AQUACROP_CROP_PARAMS_COMMIT}",
    f"AQUACROP_CROP_CLASS_DEFAULTS_{AQUACROP_CROP_CLASS_COMMIT}",
    f"AQUACROP_ROOT_DEVELOPMENT_{AQUACROP_ROOT_DEVELOPMENT_COMMIT}",
]


class CropRootDepthError(ValueError):
    """Invalid crop root-depth reference request."""


def _finite(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise CropRootDepthError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise CropRootDepthError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise CropRootDepthError(
            f"{label} must be finite and within [{minimum}, {maximum}]."
        )
    return result


def resolve_crop_stage_root_depth(
    *,
    crop_code: str,
    days_after_planting: int,
    soil_profile_depth_m: float,
    soil_profile_source_ids: list[str],
) -> dict:
    """Return a conservative crop-stage effective-root-depth reference interval.

    The upper endpoint follows AquaCrop's calendar-day potential root expansion
    curve. The lower endpoint remains Zmin because water stress, restrictive
    horizons, dry subsoil, and local cultivar differences may slow expansion.
    """
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropRootDepthError("crop_code is required.")
    if (
        isinstance(days_after_planting, bool)
        or not isinstance(days_after_planting, int)
        or days_after_planting < 1
    ):
        raise CropRootDepthError("days_after_planting must be a positive integer.")

    profile_depth = _finite(
        soil_profile_depth_m, "soil_profile_depth_m", 0.05, 10.0
    )
    if (
        not isinstance(soil_profile_source_ids, list)
        or not soil_profile_source_ids
        or any(not isinstance(item, str) or not item.strip() for item in soil_profile_source_ids)
    ):
        raise CropRootDepthError("soil_profile_source_ids must contain provenance IDs.")

    reference = CROP_ROOTING_REFERENCES.get(crop_code.strip().upper())
    if reference is None:
        return {
            "status": "UNSUPPORTED_CROP_ROOT_DEPTH_REFERENCE",
            "crop_code": crop_code,
            "reason": "NO_UNAMBIGUOUS_CALENDAR_DAY_AQUACROP_MAPPING",
            "root_depth_range_m": None,
            "operational_use_allowed": False,
        }

    z_min = reference["z_min_m"]
    z_max = reference["z_max_m"]
    if z_max > profile_depth + 1e-9:
        return {
            "status": "DEFERRED_SOIL_PROFILE_TOO_SHALLOW",
            "crop_code": crop_code,
            "aquacrop_crop": reference["aquacrop_crop"],
            "soil_profile_depth_m": profile_depth,
            "maximum_reference_root_depth_m": z_max,
            "reason": "ROOTS_MAY_EXTEND_BELOW_AVAILABLE_SOIL_PROFILE_NO_EXTRAPOLATION",
            "root_depth_range_m": None,
            "operational_use_allowed": False,
            "source_ids": ROOT_DEPTH_SOURCE_IDS + soil_profile_source_ids,
        }

    emergence_half_day = round(reference["emergence_days"] / 2.0)
    maximum_rooting_day = reference["maximum_rooting_days"]
    z_initial = z_min * AQUACROP_PROGRAM_PCT_ZMIN / 100.0

    if days_after_planting <= emergence_half_day:
        potential_depth = z_initial
    elif days_after_planting >= maximum_rooting_day:
        potential_depth = z_max
    else:
        progress = (
            (days_after_planting - emergence_half_day)
            / (maximum_rooting_day - emergence_half_day)
        )
        potential_depth = z_initial + (z_max - z_initial) * (
            progress ** (1.0 / reference["shape_factor"])
        )

    # AquaCrop's effective root zone does not fall below Zmin. The potential
    # upper curve assumes no stress or soil restrictions; actual expansion can
    # be slower, so it is not returned as a point estimate.
    upper_depth = min(z_max, max(z_min, potential_depth))
    return {
        "status": "AVAILABLE_REFERENCE_PRIOR",
        "crop_code": crop_code.strip().upper(),
        "aquacrop_crop": reference["aquacrop_crop"],
        "days_after_planting": days_after_planting,
        "root_depth_range_m": {
            "min": round(z_min, 6),
            "max": round(upper_depth, 6),
            "source_ids": ROOT_DEPTH_SOURCE_IDS,
        },
        "potential_root_depth_m": round(upper_depth, 6),
        "root_depth_model": "AQUACROP_CALENDAR_DAY_WELL_WATERED_POTENTIAL_CURVE",
        "program_pct_zmin": AQUACROP_PROGRAM_PCT_ZMIN,
        "shape_factor": reference["shape_factor"],
        "maximum_rooting_day": maximum_rooting_day,
        "soil_profile_depth_m": profile_depth,
        "soil_profile_source_ids": soil_profile_source_ids,
        "evidence_class": "MODEL_ESTIMATE_REFERENCE_PRIOR_NOT_LOCAL_CALIBRATION",
        "operational_use_allowed": False,
        "limitations": [
            "AquaCrop defaults are model reference parameters, not Yemen cultivar-specific observations.",
            "The potential upper curve assumes well-watered conditions; actual root expansion can be slower under water stress.",
            "Restrictive horizons, dry subsoil, salinity, compaction, and water-table effects are not resolved by this reference curve.",
            "No root depth is extrapolated below the supplied soil-profile depth.",
            "Only explicitly mapped calendar-day annual crops are supported; GDD crops, perennials, and trees are deferred.",
            "This interval is not a field measurement and cannot independently authorize irrigation.",
        ],
        "source_ids": ROOT_DEPTH_SOURCE_IDS + soil_profile_source_ids,
    }
