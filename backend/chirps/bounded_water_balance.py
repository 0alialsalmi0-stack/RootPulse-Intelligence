"""Deterministic bounded FAO-56 root-zone sensitivity analysis.

This module explores supplied parameter ranges without inventing point values.
It is a scenario grid, not a probability model, confidence interval, field
measurement, or operational irrigation controller. Any missing provenance or
physically invalid range is rejected or explicitly counted as an excluded
scenario. No irrigation depth, volume, or runtime is released here.
"""
from __future__ import annotations

import itertools
import math


PARAMETER_BOUNDS = {
    "et0_mm_day": (0.0, 25.0),
    "kc": (0.0, 2.5),
    "p_at_et0_5": (0.1, 0.8),
    "field_capacity": (0.0, 1.0),
    "wilting_point": (0.0, 1.0),
    "effective_root_depth_m": (0.05, 5.0),
    "effective_soil_depth_m": (0.05, 10.0),
    "previous_depletion_mm": (0.0, 1000.0),
    "effective_rainfall_mm": (0.0, 500.0),
    "net_irrigation_applied_mm": (0.0, 500.0),
}

GRID_FRACTIONS = (0.0, 0.5, 1.0)
MAX_SCENARIOS = 60000


class BoundedWaterBalanceError(ValueError):
    """Invalid or insufficiently traceable parameter range."""


def _finite(value, label: str) -> float:
    if isinstance(value, bool):
        raise BoundedWaterBalanceError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise BoundedWaterBalanceError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise BoundedWaterBalanceError(f"{label} must be finite.")
    return result


def _read_range(ranges: dict, name: str) -> tuple[float, float]:
    item = ranges.get(name)
    if not isinstance(item, dict):
        raise BoundedWaterBalanceError(f"parameter_ranges.{name} is required.")
    low = _finite(item.get("min"), f"{name}.min")
    high = _finite(item.get("max"), f"{name}.max")
    allowed_min, allowed_max = PARAMETER_BOUNDS[name]
    if low > high or low < allowed_min or high > allowed_max:
        raise BoundedWaterBalanceError(
            f"{name} must be ordered and within [{allowed_min}, {allowed_max}]."
        )
    source_ids = item.get("source_ids")
    if (not isinstance(source_ids, list) or not source_ids
            or any(not isinstance(source, str) or not source.strip()
                   for source in source_ids)):
        raise BoundedWaterBalanceError(
            f"{name}.source_ids must contain at least one non-empty provenance ID."
        )
    return low, high


def _grid_values(bounds: tuple[float, float]) -> tuple[float, ...]:
    low, high = bounds
    if low == high:
        return (low,)
    return tuple(low + (high - low) * fraction for fraction in GRID_FRACTIONS)


def analyze_bounded_root_zone_balance(
    parameter_ranges: dict,
    *,
    max_scenarios: int = MAX_SCENARIOS,
) -> dict:
    """Evaluate all low/mid/high combinations for supplied FAO-56 ranges.

    The output describes agreement or disagreement across a deterministic
    sensitivity grid. It deliberately does not convert scenario counts into
    probabilities because no probability distributions have been supplied.
    """
    if not isinstance(parameter_ranges, dict):
        raise BoundedWaterBalanceError("parameter_ranges must be an object.")
    if (isinstance(max_scenarios, bool) or not isinstance(max_scenarios, int)
            or not 1 <= max_scenarios <= MAX_SCENARIOS):
        raise BoundedWaterBalanceError(
            f"max_scenarios must be an integer from 1 to {MAX_SCENARIOS}."
        )

    bounds = {
        name: _read_range(parameter_ranges, name)
        for name in PARAMETER_BOUNDS
    }
    values = {name: _grid_values(bounds[name]) for name in PARAMETER_BOUNDS}
    scenario_count = math.prod(len(items) for items in values.values())
    if scenario_count > max_scenarios:
        raise BoundedWaterBalanceError(
            f"Scenario grid has {scenario_count} cases; limit is {max_scenarios}. "
            "Narrow the input ranges or increase max_scenarios within the supported limit."
        )

    names = tuple(PARAMETER_BOUNDS)
    valid = []
    excluded = 0
    for combination in itertools.product(*(values[name] for name in names)):
        item = dict(zip(names, combination))
        fc = item["field_capacity"]
        wp = item["wilting_point"]
        root_depth = item["effective_root_depth_m"]
        soil_depth = item["effective_soil_depth_m"]
        if fc <= wp or root_depth > soil_depth:
            excluded += 1
            continue

        taw = 1000.0 * (fc - wp) * root_depth
        previous = item["previous_depletion_mm"]
        if previous > taw:
            excluded += 1
            continue

        etc_potential = item["et0_mm_day"] * item["kc"]
        p_adjusted = min(
            0.8,
            max(0.1, item["p_at_et0_5"] + 0.04 * (5.0 - etc_potential)),
        )
        raw = p_adjusted * taw
        if previous <= raw:
            ks = 1.0
        else:
            denominator = (1.0 - p_adjusted) * taw
            ks = 0.0 if denominator <= 0 else min(
                1.0, max(0.0, (taw - previous) / denominator)
            )

        available = max(
            0.0,
            taw - previous
            + item["effective_rainfall_mm"]
            + item["net_irrigation_applied_mm"],
        )
        etc_actual = min(ks * etc_potential, available)
        depletion_unbounded = (
            previous + etc_actual
            - item["effective_rainfall_mm"]
            - item["net_irrigation_applied_mm"]
        )
        depletion = min(taw, max(0.0, depletion_unbounded))
        valid.append({
            "taw": taw,
            "raw": raw,
            "etc_potential": etc_potential,
            "etc_actual": etc_actual,
            "depletion": depletion,
            "triggered": depletion >= raw,
        })

    if not valid:
        raise BoundedWaterBalanceError(
            "No physically valid scenarios remain; review soil, root-depth and depletion ranges."
        )

    trigger_count = sum(1 for row in valid if row["triggered"])
    all_valid = excluded == 0
    if all_valid and trigger_count == len(valid):
        status = "IRRIGATION_TRIGGERED_ACROSS_GRID"
    elif all_valid and trigger_count == 0:
        status = "NO_IRRIGATION_TRIGGER_ACROSS_GRID"
    else:
        status = "UNCERTAIN_OR_INCOMPLETE_RANGE"

    def span(key: str) -> dict:
        series = [row[key] for row in valid]
        return {"minimum": round(min(series), 4), "maximum": round(max(series), 4)}

    return {
        "method": "FAO56_SINGLE_KC_LOW_MID_HIGH_SENSITIVITY_GRID",
        "status": status,
        "scenario_semantics": "DETERMINISTIC_GRID_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
        "scenario_count": scenario_count,
        "valid_scenario_count": len(valid),
        "excluded_scenario_count": excluded,
        "triggered_scenario_count": trigger_count,
        "not_triggered_scenario_count": len(valid) - trigger_count,
        "ranges_mm": {
            "total_available_water": span("taw"),
            "readily_available_water": span("raw"),
            "potential_crop_et": span("etc_potential"),
            "actual_crop_et": span("etc_actual"),
            "end_of_day_depletion": span("depletion"),
        },
        "agreement": (
            "ALL_VALID_SCENARIOS_TRIGGER"
            if all_valid and trigger_count == len(valid)
            else "NO_VALID_SCENARIO_TRIGGERS"
            if all_valid and trigger_count == 0
            else "SCENARIOS_DISAGREE_OR_INPUT_COMBINATIONS_WERE_EXCLUDED"
        ),
        "operational_recommendation_allowed": False,
        "irrigation_depth_mm": None,
        "irrigation_volume_m3": None,
        "runtime_hours": None,
        "limitations": [
            "The grid is a sensitivity envelope, not a probability distribution or statistical confidence interval.",
            "Input ranges and source IDs must be justified independently; this function does not validate the underlying sources.",
            "The single-Kc daily balance is a simplified root-zone model and does not resolve layered soil, runoff, capillary rise, salinity, drainage, or partial wetting.",
            "Agreement across this grid is not field validation and cannot independently authorize an irrigation operation.",
        ],
    }
