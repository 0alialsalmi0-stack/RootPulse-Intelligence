"""Combine crop reference Kc/height ranges with stage-period climate context."""
from __future__ import annotations

import math

from crop_reference_catalog import CropReferenceError, load_crop_catalog
from fao56_kc_adjustment import (
    Fao56KcAdjustmentError,
    adjust_fao56_kc_end_for_stage,
    adjust_fao56_kc_mid_for_stage,
)


class CropStageKcAdjustmentError(ValueError):
    """Raised when crop reference metadata cannot be interpreted safely."""


def _parameter_values(value, name):
    if value is None:
        return []
    if isinstance(value, bool):
        raise CropStageKcAdjustmentError(f"{name} cannot be boolean.")
    if isinstance(value, (int, float)):
        raw = [value]
    elif isinstance(value, dict):
        if value.get("value") is not None:
            raw = [value["value"]]
        elif isinstance(value.get("values"), list):
            raw = value["values"]
        elif isinstance(value.get("range"), (list, tuple)):
            raw = list(value["range"])
        elif isinstance(value.get("range"), dict):
            raw = [value["range"].get("min"), value["range"].get("max")]
        elif value.get("min") is not None and value.get("max") is not None:
            raw = [value["min"], value["max"]]
        else:
            return []
    else:
        raise CropStageKcAdjustmentError(f"{name} has an unsupported reference shape.")

    values = []
    for item in raw:
        if isinstance(item, bool):
            raise CropStageKcAdjustmentError(f"{name} contains a boolean.")
        try:
            number = float(item)
        except (TypeError, ValueError) as exc:
            raise CropStageKcAdjustmentError(f"{name} contains a non-numeric value.") from exc
        if not math.isfinite(number) or not 0 <= number <= 3:
            raise CropStageKcAdjustmentError(f"{name} is outside the Kc range [0, 3].")
        values.append(number)
    return sorted(set(values))


def _height_range(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        if value.get("min") is not None and value.get("max") is not None:
            low, high = value["min"], value["max"]
        elif value.get("value") is not None:
            low = high = value["value"]
        elif isinstance(value.get("range"), (list, tuple)) and len(value["range"]) == 2:
            low, high = value["range"]
        else:
            return None
    else:
        low = high = value
    try:
        low, high = float(low), float(high)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(low) or not math.isfinite(high) or low > high:
        return None
    return {"min": low, "max": high}


def _crop_variants(crop):
    scenarios = crop.get("management_scenarios") or []
    if not scenarios:
        return [{
            "id": None,
            "kc_mid": crop.get("kc_mid"),
            "kc_end": crop.get("kc_end"),
            "crop_height_m": crop.get("crop_height_m"),
        }]
    variants = []
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        variants.append({
            "id": scenario.get("id"),
            "kc_mid": scenario.get("kc_mid") if scenario.get("kc_mid") is not None else crop.get("kc_mid"),
            "kc_end": scenario.get("kc_end") if scenario.get("kc_end") is not None else crop.get("kc_end"),
            "crop_height_m": (
                scenario.get("crop_height_m")
                if scenario.get("crop_height_m") is not None
                else crop.get("crop_height_m")
            ),
        })
    return variants


def _stage_mean(stage_context):
    if not isinstance(stage_context, dict):
        return None, "STAGE_CLIMATE_CONTEXT_MISSING"
    if stage_context.get("status") == "COMPLETE_STAGE_PERIOD":
        return stage_context.get("stage_mean_inputs"), "COMPLETE_STAGE_PERIOD"
    if stage_context.get("status") == "PROVISIONAL_STAGE_TO_DATE":
        return stage_context.get("provisional_stage_to_date_means"), "PROVISIONAL_STAGE_TO_DATE"
    return None, stage_context.get("status", "STAGE_CLIMATE_CONTEXT_MISSING")


def _combined_range(values):
    if not values:
        return None
    return {"min": min(values), "max": max(values)}


def build_crop_stage_kc_adjustment(
    crop_code: str,
    stage_climate_context: dict | None,
) -> dict:
    """Calculate independently available mid/end Kc climate adjustments.

    Complete stage means yield reference adjustments. Stage-to-date means yield
    explicitly provisional adjustments. Neither state authorizes irrigation.
    """
    base = {
        "status": "UNAVAILABLE",
        "crop_code": crop_code,
        "kc_mid": {"status": "UNAVAILABLE", "adjusted_range": None},
        "kc_end": {"status": "UNAVAILABLE", "adjusted_range": None},
        "operational_use_allowed": False,
    }
    if not isinstance(crop_code, str) or not crop_code.strip():
        return {**base, "reason": "CROP_CODE_MISSING"}
    if not isinstance(stage_climate_context, dict):
        return {**base, "reason": "STAGE_CLIMATE_CONTEXT_MISSING"}
    if stage_climate_context.get("operational_use_allowed") is not False:
        return {**base, "reason": "STAGE_CLIMATE_CONTEXT_NOT_MARKED_NON_OPERATIONAL"}

    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise CropStageKcAdjustmentError("Crop reference catalogue is unavailable.") from exc
    if catalog.get("operational_use_allowed") is not False:
        raise CropStageKcAdjustmentError(
            "Crop coefficient reference catalogue must remain non-operational."
        )
    crop = next(
        (item for item in catalog.get("crops", []) if item.get("code") == crop_code.strip().upper()),
        None,
    )
    if crop is None:
        return {**base, "reason": "CROP_NOT_IN_REFERENCE_CATALOGUE"}

    variants = _crop_variants(crop)
    mid_kc_values, mid_heights = [], []
    end_kc_values, end_heights = [], []
    included_variants = set()
    excluded_variants = []
    for variant in variants:
        height = _height_range(variant.get("crop_height_m"))
        mid_values = _parameter_values(variant.get("kc_mid"), "kc_mid")
        end_values = _parameter_values(variant.get("kc_end"), "kc_end")
        if height is None:
            excluded_variants.append({
                "scenario_id": variant.get("id"),
                "reason": "CROP_HEIGHT_REFERENCE_UNAVAILABLE",
            })
            continue
        if mid_values:
            mid_kc_values.extend(mid_values)
            mid_heights.append(height)
            included_variants.add(variant.get("id"))
        if end_values:
            end_kc_values.extend(end_values)
            end_heights.append(height)
            included_variants.add(variant.get("id"))

    mid_range = _combined_range(mid_kc_values)
    end_range = _combined_range(end_kc_values)
    mid_height_range = (
        _combined_range([item["min"] for item in mid_heights])
        if mid_heights else None
    )
    if mid_heights:
        mid_height_range = {
            "min": min(item["min"] for item in mid_heights),
            "max": max(item["max"] for item in mid_heights),
        }
    end_height_range = (
        {
            "min": min(item["min"] for item in end_heights),
            "max": max(item["max"] for item in end_heights),
        }
        if end_heights else None
    )

    mid_context, mid_context_status = _stage_mean(
        stage_climate_context.get("mid_season")
    )
    end_context, end_context_status = _stage_mean(
        stage_climate_context.get("late_season")
    )

    mid_result = {
        "status": "CROP_KC_OR_HEIGHT_REFERENCE_UNAVAILABLE",
        "equation": "FAO56_EQ_62",
        "tabulated_range": mid_range,
        "adjusted_range": None,
        "climate_period_status": mid_context_status,
        "source_id": (stage_climate_context.get("mid_season") or {}).get("source_id"),
        "stage_period": (stage_climate_context.get("mid_season") or {}).get("stage_period"),
    }
    if mid_range is not None and mid_height_range is not None and mid_context is not None:
        try:
            calculated = adjust_fao56_kc_mid_for_stage(
                kc_mid_tab=mid_range,
                crop_height_m=mid_height_range,
                wind_speed_10m_mean_m_s=mid_context.get(
                    "wind_speed_10m_mean_stage_mean_m_s"
                ),
                relative_humidity_2m_min_percent=mid_context.get(
                    "relative_humidity_2m_min_stage_mean_percent"
                ),
            )
            mid_result.update({
                "status": (
                    "COMPLETE_STAGE_MEAN_ADJUSTMENT"
                    if mid_context_status == "COMPLETE_STAGE_PERIOD"
                    else "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
                ),
                "adjusted_range": calculated["kc_adjusted_range"],
                "stage_mean_inputs": calculated["stage_mean_inputs"],
            })
        except Fao56KcAdjustmentError as exc:
            mid_result.update({
                "status": "OUTSIDE_FAO56_DOMAIN_OR_INVALID_INPUT",
                "reason": str(exc),
            })
    elif mid_range is not None and mid_height_range is not None:
        mid_result["status"] = "STAGE_CLIMATE_MEAN_UNAVAILABLE"

    end_result = {
        "status": "CROP_KC_OR_HEIGHT_REFERENCE_UNAVAILABLE",
        "equation": "FAO56_EQ_65",
        "tabulated_range": end_range,
        "adjusted_range": None,
        "climate_period_status": end_context_status,
        "source_id": (stage_climate_context.get("late_season") or {}).get("source_id"),
        "stage_period": (stage_climate_context.get("late_season") or {}).get("stage_period"),
    }
    if end_range is not None and max(end_range.values()) <= 0.45:
        end_result.update({
            "status": "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45",
            "adjusted_range": {
                "min": end_range["min"],
                "max": end_range["max"],
                "units": "dimensionless",
            },
        })
    elif end_range is not None and end_height_range is not None:
        try:
            calculated = adjust_fao56_kc_end_for_stage(
                kc_end_tab=end_range,
                crop_height_m=end_height_range if end_context is not None else None,
                wind_speed_10m_mean_m_s=(
                    end_context.get("wind_speed_10m_mean_stage_mean_m_s")
                    if end_context is not None else None
                ),
                relative_humidity_2m_min_percent=(
                    end_context.get("relative_humidity_2m_min_stage_mean_percent")
                    if end_context is not None else None
                ),
            )
            if calculated["status"] in {
                "ADJUSTED",
                "PARTIALLY_ADJUSTED_KC_END_RANGE_CROSSES_0_45",
            }:
                end_result.update({
                    "status": (
                        "COMPLETE_STAGE_MEAN_ADJUSTMENT"
                        if end_context_status == "COMPLETE_STAGE_PERIOD"
                        else "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
                    ),
                    "adjusted_range": calculated["kc_adjusted_range"],
                    "stage_mean_inputs": calculated["stage_mean_inputs"],
                })
            else:
                end_result.update({
                    "status": calculated["status"],
                    "adjusted_range": calculated["kc_adjusted_range"],
                })
        except Fao56KcAdjustmentError as exc:
            end_result.update({
                "status": "OUTSIDE_FAO56_DOMAIN_OR_INVALID_INPUT",
                "reason": str(exc),
            })
    elif end_range is not None:
        end_result["status"] = "STAGE_CLIMATE_MEAN_UNAVAILABLE"

    available = any(item.get("adjusted_range") is not None for item in (mid_result, end_result))
    if not available:
        overall = "UNAVAILABLE"
    elif all(
        item["status"] in {
            "COMPLETE_STAGE_MEAN_ADJUSTMENT",
            "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45",
        }
        for item in (mid_result, end_result)
    ):
        overall = "COMPLETE_REFERENCE_ADJUSTMENT"
    else:
        overall = "PARTIAL_OR_PROVISIONAL_REFERENCE_ADJUSTMENT"

    return {
        "status": overall,
        "crop_code": crop_code.strip().upper(),
        "kc_mid": mid_result,
        "kc_end": end_result,
        "crop_height_reference_range_m": {
            "mid_season": mid_height_range,
            "late_season": end_height_range,
        },
        "management_scenario_count": len(variants),
        "management_scenario_ids_considered": [
            item.get("id") for item in variants if item.get("id") is not None
        ],
        "management_scenarios_aggregated": len(variants) > 1,
        "management_scenario_values_are_outer_reference_envelope": True,
        "management_variants_included": len(included_variants),
        "management_variants_excluded": excluded_variants,
        "reference_height_is_not_live_canopy_measurement": True,
        "input_ranges_are_statistical_confidence_intervals": False,
        "operational_use_allowed": False,
        "limitations": [
            "FAO-56 mid-season and late-season coefficients use separate stage-period climate means.",
            "Provisional stage-to-date means are estimates, not complete stage averages.",
            "Kc_end is adjusted only when its tabulated value is greater than 0.45.",
            "Crop height comes from a reference catalogue, not a live canopy measurement.",
            "These coefficients do not calculate ETc, root-zone depletion or irrigation amount.",
        ],
    }
