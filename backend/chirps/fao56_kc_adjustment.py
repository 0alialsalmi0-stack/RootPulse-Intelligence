"""FAO-56 climate adjustment for tabulated mid- and end-season Kc.

Implements FAO-56 Eq. 62. Initial Kc is deliberately not adjusted here.
Inputs must be daily mean wind at 10 m and daily minimum RH; the wind is
converted to 2 m with FAO-56 Eq. 47. Output is a bounded sensitivity envelope,
not a confidence interval or an operational irrigation coefficient.
"""
from __future__ import annotations

import itertools
import math
from typing import Any


WIND_10M_TO_2M_FACTOR = 4.87 / math.log(67.8 * 10.0 - 5.42)


class Fao56KcAdjustmentError(ValueError):
    """Raised when climate-adjustment inputs are malformed or out of range."""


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


def _envelope(values: list[float], name: str) -> dict:
    if not values or any(not math.isfinite(value) for value in values):
        raise Fao56KcAdjustmentError(f"{name} could not be calculated safely.")
    low, high = min(values), max(values)
    if low < 0 or high > 3:
        raise Fao56KcAdjustmentError(
            f"{name} falls outside the supported Kc envelope [0, 3]."
        )
    return {"min": round(low, 6), "max": round(high, 6), "units": "dimensionless"}


def adjust_fao56_kc_for_climate(
    *,
    kc_mid: float | dict,
    kc_end: float | dict,
    crop_height_m: float | dict,
    wind_speed_10m_mean_m_s: float | dict,
    relative_humidity_2m_min_percent: float | dict,
) -> dict:
    """Apply FAO-56 Eq. 62 to Kc_mid and Kc_end, preserving input ranges.

    FAO-56 adjustment domain: crop height 0.1–10 m, wind speed at 2 m
    1–6 m/s, and RHmin 20–80%. Values outside the domain are not clamped.
    """
    mid = _numeric_range(kc_mid, "kc_mid", 0.0, 3.0)
    end = _numeric_range(kc_end, "kc_end", 0.0, 3.0)
    height = _numeric_range(crop_height_m, "crop_height_m", 0.1, 10.0)
    wind10 = _numeric_range(
        wind_speed_10m_mean_m_s, "wind_speed_10m_mean_m_s", 0.0, 100.0
    )
    rhmin = _numeric_range(
        relative_humidity_2m_min_percent,
        "relative_humidity_2m_min_percent",
        0.0,
        100.0,
    )

    wind2 = (
        wind10[0] * WIND_10M_TO_2M_FACTOR,
        wind10[1] * WIND_10M_TO_2M_FACTOR,
    )
    if wind2[0] < 1.0 or wind2[1] > 6.0:
        raise Fao56KcAdjustmentError(
            "Derived 2 m wind speed must remain within the FAO-56 domain [1, 6] m/s."
        )
    if rhmin[0] < 20.0 or rhmin[1] > 80.0:
        raise Fao56KcAdjustmentError(
            "Daily minimum relative humidity must remain within the FAO-56 domain [20, 80]%."
        )

    def correction(u2: float, humidity: float, crop_height: float) -> float:
        return (
            0.04 * (u2 - 2.0) - 0.004 * (humidity - 45.0)
        ) * (crop_height / 3.0) ** 0.3

    deltas = [
        correction(u2, humidity, crop_height)
        for u2, humidity, crop_height in itertools.product(
            wind2, rhmin, height
        )
    ]
    mid_values = [
        base + delta
        for base, delta in itertools.product(mid, deltas)
    ]
    end_values = [
        base + delta
        for base, delta in itertools.product(end, deltas)
    ]
    return {
        "status": "ADJUSTED",
        "equation": "FAO56_EQ_62",
        "wind_conversion": "FAO56_EQ_47_LOG_PROFILE_10M_TO_2M",
        "wind_speed_2m_derived_m_s": {
            "min": round(wind2[0], 6),
            "max": round(wind2[1], 6),
            "units": "m/s",
        },
        "climate_inputs": {
            "crop_height_m": {"min": height[0], "max": height[1]},
            "wind_speed_10m_mean_m_s": {"min": wind10[0], "max": wind10[1]},
            "relative_humidity_2m_min_percent": {"min": rhmin[0], "max": rhmin[1]},
        },
        "adjustment_delta": {
            "min": round(min(deltas), 6),
            "max": round(max(deltas), 6),
            "units": "dimensionless",
        },
        "kc_mid_adjusted_range": _envelope(mid_values, "Adjusted Kc_mid"),
        "kc_end_adjusted_range": _envelope(end_values, "Adjusted Kc_end"),
        "kc_initial_adjusted": False,
        "input_ranges_are_statistical_confidence_intervals": False,
        "operational_use_allowed": False,
        "limitations": [
            "Uses daily mean 10 m wind converted to 2 m with FAO-56 Eq. 47.",
            "Requires daily minimum relative humidity, not daily mean humidity.",
            "Crop height is a reference range, not a live canopy-height observation.",
            "FAO-56 Eq. 62 does not adjust initial Kc.",
            "This adjustment alone does not calculate ETc or authorize irrigation.",
        ],
    }
