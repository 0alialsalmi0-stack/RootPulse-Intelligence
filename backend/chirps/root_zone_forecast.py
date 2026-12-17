"""Multi-day bounded FAO-56 root-zone forecast.

The engine propagates deterministic outer ranges instead of inventing a single
soil-water state. It is a forecast/sensitivity product, not a probability
model, field measurement, or operational irrigation controller.
"""
from __future__ import annotations

import itertools
import math
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


STATIC_BOUNDS = {
    "field_capacity": (0.0, 1.0),
    "wilting_point": (0.0, 1.0),
    "effective_root_depth_m": (0.05, 2.0),
    "effective_soil_depth_m": (0.05, 2.0),
    "p_at_et0_5": (0.1, 0.8),
    "kc": (0.0, 2.5),
    "initial_depletion_mm": (0.0, 1000.0),
}
FORCING_BOUNDS = {
    "et0_mm_day": (0.0, 25.0),
    "effective_rainfall_mm": (0.0, 500.0),
    "net_irrigation_applied_mm": (0.0, 500.0),
}
GRID_FRACTIONS = (0.0, 0.5, 1.0)
MAX_STATIC_SCENARIOS = 2187
MAX_FORECAST_DAYS = 7


class RootZoneForecastError(ValueError):
    """Invalid or insufficiently traceable root-zone forecast input."""


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise RootZoneForecastError(f"{label} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RootZoneForecastError(f"{label} must be numeric.") from exc
    if not math.isfinite(number):
        raise RootZoneForecastError(f"{label} must be finite.")
    return number


def _range(item: Any, label: str, limits: tuple[float, float]) -> tuple[float, float]:
    if not isinstance(item, dict):
        raise RootZoneForecastError(f"{label} must be an object with min, max and source_ids.")
    low = _finite(item.get("min"), f"{label}.min")
    high = _finite(item.get("max"), f"{label}.max")
    if low > high or low < limits[0] or high > limits[1]:
        raise RootZoneForecastError(
            f"{label} must be ordered and within [{limits[0]}, {limits[1]}]."
        )
    source_ids = item.get("source_ids")
    if (not isinstance(source_ids, list) or not source_ids
            or any(not isinstance(source, str) or not source.strip() for source in source_ids)):
        raise RootZoneForecastError(f"{label}.source_ids must contain provenance identifiers.")
    return low, high


def _grid(bounds: tuple[float, float]) -> tuple[float, ...]:
    low, high = bounds
    if low == high:
        return (low,)
    return tuple(low + (high - low) * fraction for fraction in GRID_FRACTIONS)


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _step(
    depletion: float,
    taw: float,
    p_reference: float,
    kc: float,
    et0: float,
    effective_rain: float,
    net_irrigation: float,
) -> tuple[float, float, float, float]:
    etc_potential = et0 * kc
    p_adjusted = _clamp(p_reference + 0.04 * (5.0 - etc_potential), 0.1, 0.8)
    raw = p_adjusted * taw
    if depletion <= raw:
        ks = 1.0
    else:
        denominator = (1.0 - p_adjusted) * taw
        ks = 0.0 if denominator <= 0 else _clamp((taw - depletion) / denominator, 0.0, 1.0)
    available = max(0.0, taw - depletion + effective_rain + net_irrigation)
    etc_actual = min(ks * etc_potential, available)
    unbounded = depletion + etc_actual - effective_rain - net_irrigation
    new_depletion = _clamp(unbounded, 0.0, taw)
    excess_water = max(0.0, -unbounded)
    return new_depletion, raw, etc_potential, excess_water


def forecast_root_zone_balance(payload: dict) -> dict:
    """Propagate a conservative root-zone depletion envelope for up to seven days.

    Static crop/soil ranges are retained across the horizon. Each day's weather,
    effective-rainfall and actually-applied irrigation ranges are propagated as
    bounded inputs. The interval propagation is intentionally conservative and
    does not interpret scenario counts as probabilities.
    """
    if not isinstance(payload, dict):
        raise RootZoneForecastError("Payload must be an object.")
    farm_id = payload.get("farm_id")
    crop_code = payload.get("crop_code")
    timezone_name = payload.get("timezone")
    if not isinstance(farm_id, str) or not farm_id.strip():
        raise RootZoneForecastError("farm_id is required.")
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise RootZoneForecastError("crop_code is required.")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise RootZoneForecastError("timezone must be a valid IANA timezone.")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise RootZoneForecastError("timezone must be a valid IANA timezone.") from exc
    try:
        start_date = date.fromisoformat(payload.get("start_date", ""))
    except (TypeError, ValueError) as exc:
        raise RootZoneForecastError("start_date must use YYYY-MM-DD.") from exc

    parameter_ranges = payload.get("parameter_ranges")
    if not isinstance(parameter_ranges, dict):
        raise RootZoneForecastError("parameter_ranges must be an object.")
    static_bounds = {
        name: _range(parameter_ranges.get(name), f"parameter_ranges.{name}", limits)
        for name, limits in STATIC_BOUNDS.items()
    }
    if static_bounds["field_capacity"][0] <= static_bounds["wilting_point"][1]:
        # Overlapping marginal ranges can contain physically invalid pairs. Those
        # combinations are excluded below; complete ordering is not fabricated.
        pass

    forcing = payload.get("daily_forcing")
    if not isinstance(forcing, list) or not 1 <= len(forcing) <= MAX_FORECAST_DAYS:
        raise RootZoneForecastError(f"daily_forcing must contain 1 to {MAX_FORECAST_DAYS} days.")

    expected_dates = [(start_date + timedelta(days=i)).isoformat() for i in range(len(forcing))]
    parsed_forcing = []
    for index, item in enumerate(forcing):
        if not isinstance(item, dict) or item.get("date") != expected_dates[index]:
            raise RootZoneForecastError("daily_forcing dates must be consecutive and start at start_date.")
        parsed_forcing.append({
            name: _range(item.get(name), f"daily_forcing[{index}].{name}", limits)
            for name, limits in FORCING_BOUNDS.items()
        })

    values = {name: _grid(bounds) for name, bounds in static_bounds.items()}
    scenario_count = math.prod(len(items) for items in values.values())
    if scenario_count > MAX_STATIC_SCENARIOS:
        raise RootZoneForecastError("Static scenario grid exceeds the supported limit.")

    names = tuple(STATIC_BOUNDS)
    scenarios = []
    excluded = 0
    for combination in itertools.product(*(values[name] for name in names)):
        item = dict(zip(names, combination))
        fc = item["field_capacity"]
        wp = item["wilting_point"]
        root = item["effective_root_depth_m"]
        soil_depth = item["effective_soil_depth_m"]
        if fc <= wp or root > soil_depth:
            excluded += 1
            continue
        taw = 1000.0 * (fc - wp) * root
        initial = item["initial_depletion_mm"]
        if taw <= 0 or initial > taw:
            excluded += 1
            continue
        scenarios.append({
            "taw": taw,
            "p": item["p_at_et0_5"],
            "kc": item["kc"],
            "depletion_min": initial,
            "depletion_max": initial,
        })
    if not scenarios:
        raise RootZoneForecastError("No physically valid soil/crop scenarios remain.")

    daily_results = []
    for index, day in enumerate(parsed_forcing):
        forcing_values = {name: _grid(bounds) for name, bounds in day.items()}
        next_minima = []
        next_maxima = []
        raw_minima = []
        raw_maxima = []
        etc_minima = []
        etc_maxima = []
        excess_maxima = []
        for scenario in scenarios:
            local_depletions = []
            local_raw = []
            local_etc = []
            local_excess = []
            for et0, rain, irrigation in itertools.product(
                forcing_values["et0_mm_day"],
                forcing_values["effective_rainfall_mm"],
                forcing_values["net_irrigation_applied_mm"],
            ):
                _, raw_at_forcing, _, _ = _step(
                    scenario["depletion_min"], scenario["taw"], scenario["p"],
                    scenario["kc"], et0, rain, irrigation,
                )
                candidate_depletions = {
                    scenario["depletion_min"],
                    scenario["depletion_max"],
                    _clamp(raw_at_forcing, scenario["depletion_min"], scenario["depletion_max"]),
                }
                for depletion in candidate_depletions:
                    new_d, raw, etc, excess = _step(
                        depletion, scenario["taw"], scenario["p"], scenario["kc"],
                        et0, rain, irrigation,
                    )
                    local_depletions.append(new_d)
                    local_raw.append(raw)
                    local_etc.append(etc)
                    local_excess.append(excess)
            next_minima.append(min(local_depletions))
            next_maxima.append(max(local_depletions))
            raw_minima.append(min(local_raw))
            raw_maxima.append(max(local_raw))
            etc_minima.append(min(local_etc))
            etc_maxima.append(max(local_etc))
            excess_maxima.append(max(local_excess))
            scenario["depletion_min"] = min(local_depletions)
            scenario["depletion_max"] = max(local_depletions)

        depletion_min = min(next_minima)
        depletion_max = max(next_maxima)
        raw_min = min(raw_minima)
        raw_max = max(raw_maxima)
        if depletion_min >= raw_max:
            status = "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE"
        elif depletion_max < raw_min:
            status = "NO_IRRIGATION_TRIGGER_ACROSS_ENVELOPE"
        else:
            status = "TRIGGER_UNCERTAIN_ACROSS_ENVELOPE"
        daily_results.append({
            "date": expected_dates[index],
            "status": status,
            "root_zone_depletion_mm": {
                "min": round(depletion_min, 3), "max": round(depletion_max, 3)
            },
            "readily_available_water_mm": {
                "min": round(raw_min, 3), "max": round(raw_max, 3)
            },
            "potential_etc_mm": {
                "min": round(min(etc_minima), 3), "max": round(max(etc_maxima), 3)
            },
            "maximum_excess_water_mm": round(max(excess_maxima), 3),
            "operational_irrigation_instruction_allowed": False,
        })

    first = daily_results[0]
    if all(day["status"] == "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE" for day in daily_results):
        overall = "TRIGGER_REACHED_THROUGHOUT_FORECAST"
    elif any(day["status"] == "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE" for day in daily_results):
        overall = "TRIGGER_REACHED_IN_PART_OF_FORECAST"
    elif all(day["status"] == "NO_IRRIGATION_TRIGGER_ACROSS_ENVELOPE" for day in daily_results):
        overall = "NO_TRIGGER_THROUGHOUT_FORECAST"
    else:
        overall = "UNCERTAIN_OR_INCOMPLETE_EVIDENCE"

    return {
        "model": "ROOTPULSE_FAO56_BOUNDED_DAILY_ROOT_ZONE_FORECAST_V1",
        "farm_id": farm_id.strip(),
        "crop_code": crop_code.strip().upper(),
        "timezone": timezone_name,
        "date_semantics": "FARM_LOCAL_CALENDAR_DATE",
        "start_date": start_date.isoformat(),
        "forecast_day_count": len(daily_results),
        "status": overall,
        "scenario_semantics": "DETERMINISTIC_OUTER_ENVELOPE_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
        "static_scenario_count": scenario_count,
        "valid_static_scenario_count": len(scenarios),
        "excluded_static_scenario_count": excluded,
        "daily_forecast": daily_results,
        "source_provenance": {
            "parameter_ranges": {
                name: list(parameter_ranges[name]["source_ids"])
                for name in STATIC_BOUNDS
            },
            "daily_forcing": [
                {
                    "date": expected_dates[index],
                    **{
                        name: list(item[name]["source_ids"])
                        for name in FORCING_BOUNDS
                    },
                }
                for index, item in enumerate(forcing)
            ],
        },
        "operational_irrigation_instruction_allowed": False,
        "irrigation_depth_mm": None,
        "irrigation_volume_m3": None,
        "pump_runtime_hours": None,
        "limitations": [
            "SoilGrids-style marginal ranges and crop reference ranges form an outer sensitivity envelope, not a statistical confidence interval.",
            "Initial depletion uncertainty is propagated; it is not silently initialized to field capacity or zero depletion.",
            "Effective rainfall must be supplied as a separately modeled range; raw precipitation is not accepted as effective rainfall.",
            "Only irrigation actually applied may reduce depletion; a recommendation is never assumed to have been applied.",
            "The single-Kc balance does not resolve layered root uptake, capillary rise, salinity, detailed runoff, drainage, or partial wetting.",
            "A robust modeled trigger is a risk signal, not field validation or an automatic pump command.",
        ],
    }
