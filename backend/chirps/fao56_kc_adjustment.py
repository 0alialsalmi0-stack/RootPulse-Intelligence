"""FAO-56 stage-average climate adjustment for tabulated crop coefficients.

Kc_mid uses Eq. 62 with mean wind/RHmin over the mid-season stage.
Kc_end uses Eq. 65 with mean wind/RHmin over the late-season stage, and
only when tabulated Kc_end > 0.45. Daily forecast values are not substitutes
for whole-stage climatic means.
"""
from __future__ import annotations

import itertools
import math
from typing import Any


WIND_10M_TO_2M_FACTOR = 4.87 / math.log(67.8 * 10.0 - 5.42)


class Fao56KcAdjustmentError(ValueError):
    """Raised when stage-average climate inputs are malformed or out of range."""


def _numeric_range(value: Any, name: str, minimum: float, maximum: float) -> tuple[float, float]:
    if isinstance(value, bool):
        raise Fao56KcAdjustmentError(f"{name} must be numeric, not boolean.")
    if isinstance(value, dict):
        if value.get("value") is not None:
            low = high = value.get("value")
        elif isinstance(value.get("range"), (list, tuple)) and len(value["range"]) == 2:
            low, high = value["range"]
        elif isinstance(value.get("values"), list) and value["values"]:
            low, high = min(value["values"]), max(value["values"])
        else:
            low, high = value.get("min"), value.get("max")
    else:
        low = high = value
    try:
        low, high = float(low), float(high)
    except (TypeError, ValueError) as exc:
        raise Fao56KcAdjustmentError(f"{name} must be a number or min/max range.") from exc
    if not math.isfinite(low) or not math.isfinite(high):
        raise Fao56KcAdjustmentError(f"{name} must be finite.")
    if low > high or low < minimum or high > maximum:
        raise Fao56KcAdjustmentError(
            f"{name} must be ordered and within [{minimum}, {maximum}]."
        )
    return low, high


def _kc_envelope(values: list[float], name: str) -> dict:
    if not values or any(not math.isfinite(value) for value in values):
        raise Fao56KcAdjustmentError(f"{name} could not be calculated safely.")
    low, high = min(values), max(values)
    if low < 0 or high > 3:
        raise Fao56KcAdjustmentError(
            f"{name} falls outside the supported Kc envelope [0, 3]."
        )
    return {"min": round(low, 6), "max": round(high, 6), "units": "dimensionless"}


def _stage_climate_inputs(
    *,
    crop_height_m: float | dict,
    wind_speed_10m_mean_m_s: float | dict,
    relative_humidity_2m_min_percent: float | dict,
    height_min: float,
    height_max: float,
    stage_name: str,
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    height = _numeric_range(crop_height_m, f"{stage_name}.crop_height_m", height_min, height_max)
    wind10 = _numeric_range(
        wind_speed_10m_mean_m_s,
        f"{stage_name}.wind_speed_10m_mean_m_s",
        0.0,
        100.0,
    )
    rhmin = _numeric_range(
        relative_humidity_2m_min_percent,
        f"{stage_name}.relative_humidity_2m_min_percent",
        20.0,
        80.0,
    )
    wind2 = (
        wind10[0] * WIND_10M_TO_2M_FACTOR,
        wind10[1] * WIND_10M_TO_2M_FACTOR,
    )
    if wind2[0] < 1.0 or wind2[1] > 6.0:
        raise Fao56KcAdjustmentError(
            f"{stage_name} derived 2 m wind speed must remain within [1, 6] m/s."
        )
    return height, wind2, rhmin


def _correction_envelope(
    height: tuple[float, float],
    wind2: tuple[float, float],
    rhmin: tuple[float, float],
) -> list[float]:
    return [
        (
            0.04 * (u2 - 2.0) - 0.004 * (humidity - 45.0)
        ) * (crop_height / 3.0) ** 0.3
        for u2, humidity, crop_height in itertools.product(wind2, rhmin, height)
    ]


def adjust_fao56_kc_mid_for_stage(
    *,
    kc_mid_tab: float | dict,
    crop_height_m: float | dict,
    wind_speed_10m_mean_m_s: float | dict,
    relative_humidity_2m_min_percent: float | dict,
) -> dict:
    """Apply FAO-56 Eq. 62 using representative mid-season stage means."""
    mid = _numeric_range(kc_mid_tab, "kc_mid_tab", 0.0, 3.0)
    height, wind2, rhmin = _stage_climate_inputs(
        crop_height_m=crop_height_m,
        wind_speed_10m_mean_m_s=wind_speed_10m_mean_m_s,
        relative_humidity_2m_min_percent=relative_humidity_2m_min_percent,
        height_min=0.1,
        height_max=10.0,
        stage_name="mid_season",
    )
    if height[0] <= 0.1 or height[1] >= 10.0:
        raise Fao56KcAdjustmentError(
            "mid_season.crop_height_m must remain strictly within (0.1, 10) m."
        )
    deltas = _correction_envelope(height, wind2, rhmin)
    adjusted = _kc_envelope(
        [base + delta for base, delta in itertools.product(mid, deltas)],
        "Adjusted Kc_mid",
    )
    return {
        "status": "ADJUSTED",
        "equation": "FAO56_EQ_62",
        "kc_tabulated_range": {"min": mid[0], "max": mid[1], "units": "dimensionless"},
        "kc_adjusted_range": adjusted,
        "stage_mean_inputs": {
            "crop_height_m": {"min": height[0], "max": height[1]},
            "wind_speed_2m_m_s": {"min": round(wind2[0], 6), "max": round(wind2[1], 6)},
            "relative_humidity_2m_min_percent": {"min": rhmin[0], "max": rhmin[1]},
            "climate_period_semantics": "MEAN_OVER_MID_SEASON_GROWTH_STAGE",
        },
        "operational_use_allowed": False,
    }


def adjust_fao56_kc_end_for_stage(
    *,
    kc_end_tab: float | dict,
    crop_height_m: float | dict | None = None,
    wind_speed_10m_mean_m_s: float | dict | None = None,
    relative_humidity_2m_min_percent: float | dict | None = None,
) -> dict:
    """Apply FAO-56 Eq. 65 to Kc_end only when tabulated Kc_end > 0.45."""
    end = _numeric_range(kc_end_tab, "kc_end_tab", 0.0, 3.0)
    base = {"min": end[0], "max": end[1], "units": "dimensionless"}
    if end[1] <= 0.45:
        return {
            "status": "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45",
            "equation": "FAO56_EQ_65",
            "kc_tabulated_range": base,
            "kc_adjusted_range": base,
            "stage_mean_inputs": None,
            "operational_use_allowed": False,
        }
    if (
        crop_height_m is None
        or wind_speed_10m_mean_m_s is None
        or relative_humidity_2m_min_percent is None
    ):
        return {
            "status": "LATE_SEASON_STAGE_MEAN_CLIMATE_INPUTS_MISSING",
            "equation": "FAO56_EQ_65",
            "kc_tabulated_range": base,
            "kc_adjusted_range": None,
            "stage_mean_inputs": None,
            "operational_use_allowed": False,
        }

    height, wind2, rhmin = _stage_climate_inputs(
        crop_height_m=crop_height_m,
        wind_speed_10m_mean_m_s=wind_speed_10m_mean_m_s,
        relative_humidity_2m_min_percent=relative_humidity_2m_min_percent,
        height_min=0.1,
        height_max=15.0,
        stage_name="late_season",
    )
    deltas = _correction_envelope(height, wind2, rhmin)
    values = [end[0]] if end[0] <= 0.45 else []
    adjusted_start = max(end[0], 0.4500000001)
    if end[1] >= adjusted_start:
        values.extend(
            base_value + delta
            for base_value, delta in itertools.product(
                (adjusted_start, end[1]), deltas
            )
        )
    adjusted = _kc_envelope(values, "Adjusted Kc_end")
    return {
        "status": (
            "ADJUSTED"
            if end[0] > 0.45
            else "PARTIALLY_ADJUSTED_KC_END_RANGE_CROSSES_0_45"
        ),
        "equation": "FAO56_EQ_65",
        "kc_tabulated_range": base,
        "kc_adjusted_range": adjusted,
        "stage_mean_inputs": {
            "crop_height_m": {"min": height[0], "max": height[1]},
            "wind_speed_2m_m_s": {"min": round(wind2[0], 6), "max": round(wind2[1], 6)},
            "relative_humidity_2m_min_percent": {"min": rhmin[0], "max": rhmin[1]},
            "climate_period_semantics": "MEAN_OVER_LATE_SEASON_GROWTH_STAGE",
        },
        "operational_use_allowed": False,
    }


def adjust_fao56_stage_kc_for_climate(
    *,
    kc_mid_tab: float | dict,
    kc_end_tab: float | dict,
    mid_season_crop_height_m: float | dict,
    mid_season_wind_speed_10m_mean_m_s: float | dict,
    mid_season_relative_humidity_2m_min_percent: float | dict,
    late_season_crop_height_m: float | dict | None = None,
    late_season_wind_speed_10m_mean_m_s: float | dict | None = None,
    late_season_relative_humidity_2m_min_percent: float | dict | None = None,
) -> dict:
    """Adjust both coefficients using separate mid- and late-stage averages."""
    mid = adjust_fao56_kc_mid_for_stage(
        kc_mid_tab=kc_mid_tab,
        crop_height_m=mid_season_crop_height_m,
        wind_speed_10m_mean_m_s=mid_season_wind_speed_10m_mean_m_s,
        relative_humidity_2m_min_percent=mid_season_relative_humidity_2m_min_percent,
    )
    end = adjust_fao56_kc_end_for_stage(
        kc_end_tab=kc_end_tab,
        crop_height_m=late_season_crop_height_m,
        wind_speed_10m_mean_m_s=late_season_wind_speed_10m_mean_m_s,
        relative_humidity_2m_min_percent=late_season_relative_humidity_2m_min_percent,
    )
    return {
        "status": "ADJUSTED",
        "equation_kc_mid": mid["equation"],
        "equation_kc_end": end["equation"],
        "wind_conversion": "FAO56_EQ_47_LOG_PROFILE_10M_TO_2M",
        "kc_mid_tabulated_range": mid["kc_tabulated_range"],
        "kc_mid_adjusted_range": mid["kc_adjusted_range"],
        "kc_mid_adjustment_status": mid["status"],
        "mid_season_stage_mean_inputs": mid["stage_mean_inputs"],
        "kc_end_tabulated_range": end["kc_tabulated_range"],
        "kc_end_adjusted_range": end["kc_adjusted_range"],
        "kc_end_adjustment_status": end["status"],
        "late_season_stage_mean_inputs": end["stage_mean_inputs"],
        "input_ranges_are_statistical_confidence_intervals": False,
        "operational_use_allowed": False,
        "limitations": [
            "Climate inputs are stage-period means, not individual daily forecast values.",
            "Kc_mid and Kc_end use separate mid-season and late-season climate inputs.",
            "Kc_end is adjusted only when the tabulated Kc_end is greater than 0.45.",
            "Crop height is a reference range unless measured field canopy height is supplied.",
            "This adjustment alone does not calculate ETc or authorize irrigation.",
        ],
    }
