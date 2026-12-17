"""FAO-56 stage-average climate adjustment for tabulated crop coefficients.

Kc_mid uses Eq. 62 with mean wind/RHmin over the mid-season stage.
Kc_end uses Eq. 65 with mean wind/RHmin over the late-season stage, and
only when tabulated Kc_end > 0.45. Do not pass individual daily forecast
values as if they represented whole-stage climatic means.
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
    """Adjust Kc_mid and eligible Kc_end from stage-average climate inputs.

    FAO-56 Eq. 62: Kc_mid adjustment, 0.1 < h < 10 m.
    FAO-56 Eq. 65: Kc_end adjustment only if Kc_end(tab) > 0.45,
    with 0.1 <= h <= 15 m. Each stage uses its own climatic averages.
    """
    mid = _numeric_range(kc_mid_tab, "kc_mid_tab", 0.0, 3.0)
    end = _numeric_range(kc_end_tab, "kc_end_tab", 0.0, 3.0)
    mid_height, mid_wind2, mid_rhmin = _stage_climate_inputs(
        crop_height_m=mid_season_crop_height_m,
        wind_speed_10m_mean_m_s=mid_season_wind_speed_10m_mean_m_s,
        relative_humidity_2m_min_percent=mid_season_relative_humidity_2m_min_percent,
        height_min=0.1000001,
        height_max=9.9999999,
        stage_name="mid_season",
    )
    mid_deltas = _correction_envelope(mid_height, mid_wind2, mid_rhmin)
    mid_adjusted = _kc_envelope(
        [base + delta for base, delta in itertools.product(mid, mid_deltas)],
        "Adjusted Kc_mid",
    )

    end_adjusted = None
    end_status = "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
    end_deltas = []
    end_wind2 = None
    if end[1] > 0.45:
        if (
            late_season_crop_height_m is None
            or late_season_wind_speed_10m_mean_m_s is None
            or late_season_relative_humidity_2m_min_percent is None
        ):
            end_status = "LATE_SEASON_STAGE_MEAN_CLIMATE_INPUTS_MISSING"
        else:
            end_height, end_wind2, end_rhmin = _stage_climate_inputs(
                crop_height_m=late_season_crop_height_m,
                wind_speed_10m_mean_m_s=late_season_wind_speed_10m_mean_m_s,
                relative_humidity_2m_min_percent=late_season_relative_humidity_2m_min_percent,
                height_min=0.1,
                height_max=15.0,
                stage_name="late_season",
            )
            end_deltas = _correction_envelope(end_height, end_wind2, end_rhmin)
            # Kc_end values at or below 0.45 are not adjusted. If a supplied
            # range straddles the threshold, preserve both branches.
            end_values = [end[0]] if end[0] <= 0.45 else []
            adjusted_start = max(end[0], 0.4500000001)
            if end[1] >= adjusted_start:
                end_values.extend(
                    base + delta
                    for base, delta in itertools.product(
                        (adjusted_start, end[1]), end_deltas
                    )
                )
            end_adjusted = _kc_envelope(end_values, "Adjusted Kc_end")
            end_status = (
                "ADJUSTED"
                if end[0] > 0.45
                else "PARTIALLY_ADJUSTED_KC_END_RANGE_CROSSES_0_45"
            )

    return {
        "status": "ADJUSTED",
        "equation_kc_mid": "FAO56_EQ_62",
        "equation_kc_end": "FAO56_EQ_65",
        "wind_conversion": "FAO56_EQ_47_LOG_PROFILE_10M_TO_2M",
        "kc_mid_tabulated_range": {
            "min": mid[0], "max": mid[1], "units": "dimensionless"
        },
        "kc_mid_adjusted_range": mid_adjusted,
        "mid_season_stage_mean_inputs": {
            "crop_height_m": {"min": mid_height[0], "max": mid_height[1]},
            "wind_speed_2m_m_s": {
                "min": round(mid_wind2[0], 6), "max": round(mid_wind2[1], 6)
            },
            "relative_humidity_2m_min_percent": {
                "min": mid_rhmin[0], "max": mid_rhmin[1]
            },
            "climate_period_semantics": "MEAN_OVER_MID_SEASON_GROWTH_STAGE",
        },
        "kc_end_tabulated_range": {
            "min": end[0], "max": end[1], "units": "dimensionless"
        },
        "kc_end_adjustment_status": end_status,
        "kc_end_adjusted_range": end_adjusted,
        "late_season_stage_mean_inputs": (
            None if end_wind2 is None else {
                "crop_height_m": {
                    "min": float(late_season_crop_height_m.get("min", late_season_crop_height_m.get("max")))
                    if isinstance(late_season_crop_height_m, dict) else float(late_season_crop_height_m),
                    "max": float(late_season_crop_height_m.get("max", late_season_crop_height_m.get("min")))
                    if isinstance(late_season_crop_height_m, dict) else float(late_season_crop_height_m),
                },
                "wind_speed_2m_m_s": {
                    "min": round(end_wind2[0], 6), "max": round(end_wind2[1], 6)
                },
                "relative_humidity_2m_min_percent": {
                    "min": float(late_season_relative_humidity_2m_min_percent.get("min", late_season_relative_humidity_2m_min_percent.get("max")))
                    if isinstance(late_season_relative_humidity_2m_min_percent, dict) else float(late_season_relative_humidity_2m_min_percent),
                    "max": float(late_season_relative_humidity_2m_min_percent.get("max", late_season_relative_humidity_2m_min_percent.get("min")))
                    if isinstance(late_season_relative_humidity_2m_min_percent, dict) else float(late_season_relative_humidity_2m_min_percent),
                },
                "climate_period_semantics": "MEAN_OVER_LATE_SEASON_GROWTH_STAGE",
            }
        ),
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
