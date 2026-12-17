"""Crop-specific potential root-zone water-capacity envelope.

This module combines SoilGrids marginal water-retention quantiles with FAO
reference root-depth ranges. The output is a deterministic outer sensitivity
envelope for potential mature rooting depth, not a statistical confidence
interval, current root-zone state, stage-specific root depth, or irrigation
instruction.
"""
from __future__ import annotations

import math
from typing import Any

from crop_reference_catalog import CropReferenceError, list_crop_references


SOIL_LAYERS_M = (
    ("0-5cm", 0.00, 0.05),
    ("5-15cm", 0.05, 0.15),
    ("15-30cm", 0.15, 0.30),
    ("30-60cm", 0.30, 0.60),
    ("60-100cm", 0.60, 1.00),
    ("100-200cm", 1.00, 2.00),
)
SOILGRIDS_SOURCE_ID = "isric_soilgrids_v2_wcs_water_retention"


class CropSoilCapacityError(ValueError):
    """Raised when crop or soil reference evidence is malformed."""


def _finite(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise CropSoilCapacityError(f"{label} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CropSoilCapacityError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise CropSoilCapacityError(
            f"{label} must be finite and within [{minimum}, {maximum}]."
        )
    return number


def _crop_reference(crop_code: str) -> dict | None:
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropSoilCapacityError("crop_code is required.")
    try:
        catalog = list_crop_references()
    except CropReferenceError as exc:
        raise CropSoilCapacityError("Crop reference catalogue is unavailable.") from exc
    if catalog.get("operational_use_allowed") is not False:
        raise CropSoilCapacityError(
            "Crop reference catalogue must remain non-operational."
        )
    code = crop_code.strip().upper()
    return next(
        (item for item in catalog.get("crops", []) if item.get("code") == code),
        None,
    )


def _layer_values(soilgrids: dict, layer_id: str) -> tuple[float, float, float, float] | None:
    profiles = soilgrids.get("depth_profiles")
    if not isinstance(profiles, dict):
        raise CropSoilCapacityError("Assessed SoilGrids depth_profiles are required.")
    profile = profiles.get(layer_id)
    if not isinstance(profile, dict) or profile.get("available") is not True:
        return None

    fc = profile.get("field_capacity_reference_33kPa_m3_m3")
    wp = profile.get("wilting_point_reference_1500kPa_m3_m3")
    if not isinstance(fc, dict) or not isinstance(wp, dict):
        raise CropSoilCapacityError(f"SoilGrids quantiles are malformed for {layer_id}.")
    values = (
        _finite(fc.get("Q0.05"), f"{layer_id}.wv0033.Q0.05", 0, 1),
        _finite(fc.get("Q0.95"), f"{layer_id}.wv0033.Q0.95", 0, 1),
        _finite(wp.get("Q0.05"), f"{layer_id}.wv1500.Q0.05", 0, 1),
        _finite(wp.get("Q0.95"), f"{layer_id}.wv1500.Q0.95", 0, 1),
    )
    if values[0] > values[1] or values[2] > values[3]:
        raise CropSoilCapacityError(
            f"SoilGrids quantile ordering is invalid for {layer_id}."
        )
    return values


def _integrate_outer_bound(
    soilgrids: dict,
    root_depth_m: float,
    *,
    bound: str,
) -> dict:
    if root_depth_m > SOIL_LAYERS_M[-1][2]:
        return {
            "available": False,
            "value_mm": None,
            "reason": "ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE",
            "missing_layers": [],
            "quality_conflict_layers": [],
            "clipped_layers": [],
            "layer_details": [],
        }
    total_mm = 0.0
    missing_layers = []
    quality_conflict_layers = []
    clipped_layers = []
    layer_details = []
    for layer_id, top_m, bottom_m in SOIL_LAYERS_M:
        overlap_m = max(0.0, min(bottom_m, root_depth_m) - top_m)
        if overlap_m <= 0:
            continue
        values = _layer_values(soilgrids, layer_id)
        if values is None:
            missing_layers.append(layer_id)
            profile = soilgrids.get("depth_profiles", {}).get(layer_id, {})
            if isinstance(profile, dict) and "QUALITY_CONFLICTED" in {
                profile.get("wv0033_status"),
                profile.get("wv1500_status"),
            }:
                quality_conflict_layers.append(layer_id)
            continue
        fc_q05, fc_q95, wp_q05, wp_q95 = values
        if bound == "LOWER":
            delta_theta = fc_q05 - wp_q95
            if delta_theta < 0:
                delta_theta = 0.0
                clipped_layers.append(layer_id)
        else:
            delta_theta = fc_q95 - wp_q05
            if delta_theta < 0:
                return {
                    "available": False,
                    "value_mm": None,
                    "reason": "UPPER_WATER_CAPACITY_PHYSICALLY_INCONSISTENT",
                    "missing_layers": missing_layers,
                    "quality_conflict_layers": quality_conflict_layers,
                    "clipped_layers": clipped_layers,
                    "layer_details": layer_details,
                }
        contribution_mm = delta_theta * overlap_m * 1000.0
        total_mm += contribution_mm
        layer_details.append({
            "depth_interval": layer_id,
            "overlap_depth_m": round(overlap_m, 6),
            "outer_delta_theta_m3_m3": round(delta_theta, 6),
            "water_capacity_contribution_mm": round(contribution_mm, 4),
        })

    if missing_layers:
        return {
            "available": False,
            "value_mm": None,
            "reason": (
                "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_DEPTH_LAYER"
                if quality_conflict_layers
                else "REQUIRED_SOILGRIDS_DEPTH_LAYER_UNAVAILABLE"
            ),
            "missing_layers": missing_layers,
            "quality_conflict_layers": quality_conflict_layers,
            "clipped_layers": clipped_layers,
            "layer_details": layer_details,
        }
    return {
        "available": True,
        "value_mm": round(total_mm, 4),
        "reason": None,
        "missing_layers": [],
        "quality_conflict_layers": [],
        "clipped_layers": clipped_layers,
        "layer_details": layer_details,
    }



def build_stage_specific_soil_capacity_reference(
    crop_code: str,
    root_depth_range_m: dict | None,
    assessed_soilgrids: dict | None,
) -> dict:
    """Build a daily TAW interval from a supplied stage-specific root-depth interval.

    The lower TAW endpoint integrates the lower root-depth endpoint with the
    conservative SoilGrids lower water-retention bound. The upper endpoint
    integrates the upper root-depth endpoint with the conservative upper
    water-retention bound. Missing layers and depths beyond the SoilGrids
    profile defer the TAW result; no extrapolation is performed.
    """
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropSoilCapacityError("crop_code is required.")
    code = crop_code.strip().upper()
    if not isinstance(root_depth_range_m, dict):
        return {
            "status": "STAGE_ROOT_DEPTH_UNAVAILABLE",
            "crop_code": code,
            "taw_range_mm": None,
            "reason": "STAGE_SPECIFIC_ROOT_DEPTH_RANGE_MISSING",
            "operational_use_allowed": False,
        }

    root_min = _finite(
        root_depth_range_m.get("min"), "root_depth_range_m.min", 0.05, 5.0
    )
    root_max = _finite(
        root_depth_range_m.get("max"), "root_depth_range_m.max", 0.05, 5.0
    )
    if root_min > root_max:
        raise CropSoilCapacityError("Stage-specific root-depth range is reversed.")
    root_sources = root_depth_range_m.get("source_ids")
    if (
        not isinstance(root_sources, list)
        or not root_sources
        or any(not isinstance(item, str) or not item.strip() for item in root_sources)
    ):
        raise CropSoilCapacityError(
            "root_depth_range_m.source_ids must contain provenance IDs."
        )

    if not isinstance(assessed_soilgrids, dict):
        return {
            "status": "STAGE_TAW_RANGE_UNAVAILABLE",
            "crop_code": code,
            "root_depth_range_m": {"min": root_min, "max": root_max},
            "taw_range_mm": None,
            "reason": "ASSESSED_SOILGRIDS_PROFILE_MISSING",
            "operational_use_allowed": False,
        }
    if (
        assessed_soilgrids.get("source_id") != SOILGRIDS_SOURCE_ID
        or assessed_soilgrids.get("evidence_class") != "MODEL_ESTIMATE"
    ):
        raise CropSoilCapacityError(
            "Only assessed SoilGrids v2 MODEL_ESTIMATE evidence is accepted."
        )

    source_ids = sorted(set([SOILGRIDS_SOURCE_ID, *root_sources]))
    if root_max > SOIL_LAYERS_M[-1][2]:
        return {
            "status": "DEFERRED_SOIL_PROFILE_TOO_SHALLOW",
            "crop_code": code,
            "root_depth_range_m": {
                "min": root_min,
                "max": root_max,
                "source_ids": root_sources,
            },
            "soil_profile_depth_m": SOIL_LAYERS_M[-1][2],
            "taw_range_mm": None,
            "reason": "STAGE_ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE_NO_EXTRAPOLATION",
            "source_ids": source_ids,
            "operational_use_allowed": False,
        }

    lower = _integrate_outer_bound(
        assessed_soilgrids, root_min, bound="LOWER"
    )
    upper = _integrate_outer_bound(
        assessed_soilgrids, root_max, bound="UPPER"
    )
    if lower["available"] and upper["available"] and lower["value_mm"] <= upper["value_mm"]:
        status = "STAGE_TAW_RANGE_AVAILABLE"
        taw_range = {
            "min": lower["value_mm"],
            "max": upper["value_mm"],
            "source_ids": source_ids,
        }
        reason = None
    else:
        status = "STAGE_TAW_RANGE_UNAVAILABLE"
        taw_range = None
        quality_conflict_layers = sorted(set(
            lower.get("quality_conflict_layers", [])
            + upper.get("quality_conflict_layers", [])
        ))
        reason = (
            "SOIL_CAPACITY_OUTER_BOUNDS_INCONSISTENT"
            if lower["available"] and upper["available"]
            else (
                "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_DEPTH_LAYER"
                if quality_conflict_layers
                else "REQUIRED_SOILGRIDS_DEPTH_LAYER_UNAVAILABLE"
            )
        )
    if "quality_conflict_layers" not in locals():
        quality_conflict_layers = sorted(set(
            lower.get("quality_conflict_layers", [])
            + upper.get("quality_conflict_layers", [])
        ))

    return {
        "status": status,
        "crop_code": code,
        "root_depth_range_m": {
            "min": root_min,
            "max": root_max,
            "source_ids": root_sources,
            "interpretation": "STAGE_SPECIFIC_REFERENCE_INTERVAL_NOT_FIELD_MEASURED_ROOT_DEPTH",
        },
        "soilgrids_source_id": SOILGRIDS_SOURCE_ID,
        "soil_profile_depth_m": SOIL_LAYERS_M[-1][2],
        "lower_taw_bound": lower,
        "upper_taw_bound": upper,
        "taw_range_mm": taw_range,
        "range_semantics": (
            "DETERMINISTIC_OUTER_SENSITIVITY_ENVELOPE_FROM_SOILGRIDS_MARGINAL_Q05_Q95 "
            "AND_STAGE_ROOT_DEPTH_INTERVAL_NOT_STATISTICAL_CONFIDENCE_INTERVAL"
        ),
        "source_ids": source_ids,
        "growth_stage_applied": True,
        "current_root_zone_depletion_calculated": False,
        "operational_use_allowed": False,
        "reason": reason,
        "quality_conflict_layers": quality_conflict_layers,
        "limitations": [
            "SoilGrids water-retention values are model estimates, not local field measurements.",
            "The lower and upper endpoints combine marginal SoilGrids quantiles conservatively; they are not statistical confidence bounds.",
            "No water content, current depletion, effective rainfall, or irrigation state is inferred by this function.",
            "The result is a stage-specific TAW capacity interval only and must be combined with continuous daily water-balance replay before interpretation.",
            "No extrapolation is performed below the available 2 m SoilGrids profile.",
        ],
    }

def build_crop_soil_capacity_reference(
    crop_code: str,
    assessed_soilgrids: dict | None,
) -> dict:
    """Build potential TAW outer envelope using FAO root-depth reference bounds."""
    crop = _crop_reference(crop_code)
    if crop is None:
        return {
            "status": "UNSUPPORTED_CROP",
            "crop_code": crop_code.strip().upper() if isinstance(crop_code, str) else None,
            "reason": "CROP_NOT_IN_VERSIONED_REFERENCE_CATALOGUE",
            "operational_use_allowed": False,
        }

    root_depth = crop.get("root_depth_m")
    if not isinstance(root_depth, dict):
        return {
            "status": "ROOT_DEPTH_REFERENCE_UNAVAILABLE",
            "crop_code": crop["code"],
            "crop_reference_sources": crop.get("sources", []),
            "reason": "NO_SUPPORTED_ROOT_DEPTH_RANGE_FOR_CROP",
            "operational_use_allowed": False,
        }
    root_min = _finite(root_depth.get("min"), "root_depth_m.min", 0.05, 5.0)
    root_max = _finite(root_depth.get("max"), "root_depth_m.max", 0.05, 5.0)
    if root_min > root_max:
        raise CropSoilCapacityError("Crop root-depth reference range is reversed.")

    if not isinstance(assessed_soilgrids, dict):
        return {
            "status": "SOILGRIDS_PROFILE_UNAVAILABLE",
            "crop_code": crop["code"],
            "root_depth_reference_m": {"min": root_min, "max": root_max},
            "reason": "ASSESSED_SOILGRIDS_PROFILE_MISSING",
            "operational_use_allowed": False,
        }
    if (
        assessed_soilgrids.get("source_id") != SOILGRIDS_SOURCE_ID
        or assessed_soilgrids.get("evidence_class") != "MODEL_ESTIMATE"
    ):
        raise CropSoilCapacityError(
            "Only assessed SoilGrids v2 MODEL_ESTIMATE evidence is accepted."
        )

    lower = _integrate_outer_bound(
        assessed_soilgrids, root_min, bound="LOWER"
    )
    if root_max > SOIL_LAYERS_M[-1][2]:
        upper = {
            "available": False,
            "value_mm": None,
            "reason": "CROP_ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE",
            "missing_layers": [],
            "clipped_layers": [],
            "layer_details": [],
        }
    else:
        upper = _integrate_outer_bound(
            assessed_soilgrids, root_max, bound="UPPER"
        )

    if lower["available"] and upper["available"]:
        status = "REFERENCE_ENVELOPE_AVAILABLE"
    elif lower["available"] or upper["available"]:
        status = "PARTIAL_REFERENCE_ENVELOPE"
    else:
        status = "REFERENCE_ENVELOPE_UNAVAILABLE"

    quality_conflict_layers = sorted(set(
        lower.get("quality_conflict_layers", [])
        + upper.get("quality_conflict_layers", [])
    ))
    return {
        "status": status,
        "crop_code": crop["code"],
        "crop_name_ar": crop.get("name_ar"),
        "crop_name_en": crop.get("name_en"),
        "crop_reference_catalog_id": "ROOTPULSE_FAO56_REV1_2025_REFERENCE",
        "crop_reference_sources": crop.get("sources", []),
        "root_depth_reference_m": {
            "min": root_min,
            "max": root_max,
            "interpretation": "FAO_REFERENCE_EFFECTIVE_ROOT_DEPTH_RANGE_NOT_CURRENT_STAGE_ROOT_DEPTH",
        },
        "soilgrids_source_id": SOILGRIDS_SOURCE_ID,
        "soilgrids_evidence_class": "MODEL_ESTIMATE",
        "outer_sensitivity_envelope": {
            "lower_taw_mm": lower["value_mm"],
            "upper_taw_mm": upper["value_mm"],
            "lower_bound": lower,
            "upper_bound": upper,
            "semantics": (
                "DETERMINISTIC_OUTER_SENSITIVITY_ENVELOPE_FROM_MARGINAL_Q05_Q95 "
                "AND_FAO_ROOT_DEPTH_RANGE_NOT_STATISTICAL_CONFIDENCE_INTERVAL"
            ),
        },
        "soil_profile_depth_m": SOIL_LAYERS_M[-1][2],
        "quality_conflict_layers": quality_conflict_layers,
        "root_depth_max_exceeds_soil_profile": root_max > SOIL_LAYERS_M[-1][2],
        "growth_stage_applied": False,
        "current_effective_root_depth_inferred": False,
        "current_root_zone_depletion_calculated": False,
        "operational_use_allowed": False,
        "limitations": [
            "This is a potential mature-rooting-depth reference envelope, not the current stage-specific root zone.",
            "SoilGrids Q0.05 and Q0.95 are marginal prediction quantiles; combining opposite tails creates a deterministic outer sensitivity envelope, not a statistical confidence interval.",
            "The 33 kPa and 1500 kPa values are reference water-retention proxies, not locally measured field capacity and wilting point.",
            "No extrapolation is made below the 2 m SoilGrids profile.",
            "The envelope must not be used as current depletion or an irrigation trigger without stage-specific root depth, daily ETc, effective rainfall and continuous operation-aware water-balance state.",
        ],
    }
