"""Explicit, monthly effective-rainfall estimators.

The FAO AGLW simple empirical method is monthly, not daily. FAO documents
its use for slopes no greater than about 4-5%; it is an estimate, not a
field measurement or a daily root-zone water-balance observation.
"""
from __future__ import annotations

import math


FAO_AGLW_MONTHLY = "FAO_AGLW_MONTHLY"


def estimate_monthly_effective_rainfall(
    raw_precipitation_mm: float,
    slope_percent: float,
    method: str = FAO_AGLW_MONTHLY,
) -> dict:
    if method != FAO_AGLW_MONTHLY:
        raise ValueError("Unsupported effective-rainfall method.")
    if isinstance(raw_precipitation_mm, bool) or isinstance(slope_percent, bool):
        raise ValueError("Rainfall and slope must be numeric.")
    try:
        precipitation = float(raw_precipitation_mm)
        slope = float(slope_percent)
    except (TypeError, ValueError) as exc:
        raise ValueError("Rainfall and slope must be numeric.") from exc
    if not math.isfinite(precipitation) or precipitation < 0:
        raise ValueError("Monthly raw precipitation must be finite and non-negative.")
    if not math.isfinite(slope) or not 0 <= slope <= 5:
        raise ValueError(
            "FAO AGLW monthly method is restricted here to slopes from 0 to 5 percent."
        )

    if precipitation <= 75:
        effective = max(0.0, 0.6 * precipitation - 10.0)
        equation = "Pe=max(0, 0.6P-10)"
    else:
        effective = max(0.0, 0.8 * precipitation - 25.0)
        equation = "Pe=max(0, 0.8P-25)"

    return {
        "method": FAO_AGLW_MONTHLY,
        "temporal_resolution": "monthly",
        "raw_precipitation_mm": precipitation,
        "effective_rainfall_mm": round(min(precipitation, effective), 3),
        "slope_percent": slope,
        "equation": equation,
        "quality": "ESTIMATED",
        "operational_recommendation_allowed": False,
        "limitations": [
            "Not a daily estimator; do not distribute the monthly total across days automatically.",
            "Applicability is limited to slopes up to approximately 4-5 percent.",
            "Does not explicitly model event intensity, runoff, infiltration, or current root-zone storage.",
            "Requires local comparison with rain-gauge and soil-water observations before operational use.",
        ],
        "reference": "FAO Irrigation Water Management Training Manual, Chapter 4, sections 4.2-4.3",
        "reference_url": "https://www.fao.org/4/S2022E/s2022e08.htm",
    }
