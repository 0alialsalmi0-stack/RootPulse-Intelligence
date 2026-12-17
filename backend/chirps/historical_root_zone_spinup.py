"""Historical, provenance-aware root-zone water-balance replay.

This module propagates deterministic outer bounds. It is deliberately not a
probability model, field measurement, or irrigation controller. The caller must
supply qualified daily crop-coefficient and stage-specific root-zone capacity
ranges; this module never invents either one.
"""
from __future__ import annotations

import itertools
import math
from datetime import date, timedelta
from typing import Any

MAX_REPLAY_DAYS = 366
MAX_DAILY_SCENARIOS = 2187


class HistoricalSpinupError(ValueError):
    """Invalid, incomplete, or untraceable historical replay input."""


def _finite(value: Any, label: str, low: float, high: float) -> float:
    if isinstance(value, bool):
        raise HistoricalSpinupError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalSpinupError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or not low <= result <= high:
        raise HistoricalSpinupError(f"{label} must be finite and within [{low}, {high}].")
    return result


def _sources(value: Any, label: str) -> list[str]:
    if (not isinstance(value, list) or not value
            or any(not isinstance(item, str) or not item.strip() for item in value)):
        raise HistoricalSpinupError(f"{label} must contain non-empty provenance IDs.")
    return list(dict.fromkeys(item.strip() for item in value))


def _range(item: Any, label: str, low: float, high: float) -> tuple[float, float, list[str]]:
    if not isinstance(item, dict):
        raise HistoricalSpinupError(f"{label} is required.")
    minimum = _finite(item.get("min"), f"{label}.min", low, high)
    maximum = _finite(item.get("max"), f"{label}.max", low, high)
    if minimum > maximum:
        raise HistoricalSpinupError(f"{label} is reversed.")
    return minimum, maximum, _sources(item.get("source_ids"), f"{label}.source_ids")


def _grid(bounds: tuple[float, float]) -> tuple[float, ...]:
    low, high = bounds
    if low == high:
        return (low,)
    return (low, (low + high) / 2.0, high)


def _date(value: Any, label: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalSpinupError(f"{label} must use YYYY-MM-DD.") from exc
    if parsed.isoformat() != value:
        raise HistoricalSpinupError(f"{label} must use canonical YYYY-MM-DD.")
    return parsed


def _daily_record(record: Any, index: int, expected: date, previous_root: tuple[float, float] | None) -> dict:
    label = f"daily_records[{index}]"
    if not isinstance(record, dict):
        raise HistoricalSpinupError(f"{label} must be an object.")
    record_date = _date(record.get("date"), f"{label}.date")
    if record_date != expected:
        raise HistoricalSpinupError("Daily replay records must be consecutive from planting_date through assessment_date.")

    et0 = _finite(record.get("et0_mm_day"), f"{label}.et0_mm_day", 0.0, 25.0)
    et0_sources = _sources(record.get("et0_source_ids"), f"{label}.et0_source_ids")
    kc_min, kc_max, kc_sources = _range(record.get("kc_range"), f"{label}.kc_range", 0.0, 2.5)
    p_min, p_max, p_sources = _range(
        record.get("p_at_et0_5_range"), f"{label}.p_at_et0_5_range", 0.1, 0.8
    )
    taw_min, taw_max, taw_sources = _range(
        record.get("taw_range_mm"), f"{label}.taw_range_mm", 0.001, 2000.0
    )
    root_min, root_max, root_sources = _range(
        record.get("root_depth_range_m"), f"{label}.root_depth_range_m", 0.01, 5.0
    )
    if previous_root is not None and (
        root_min + 1e-9 < previous_root[0] or root_max + 1e-9 < previous_root[1]
    ):
        raise HistoricalSpinupError(
            f"{label}.root_depth_range_m must not shrink during a crop-cycle replay."
        )
    if previous_root is not None and (
        taw_min + 1e-9 < previous_root[2] or taw_max + 1e-9 < previous_root[3]
    ):
        raise HistoricalSpinupError(
            f"{label}.taw_range_mm must not shrink while the supplied root-depth envelope expands."
        )

    raw_rain = _finite(
        record.get("raw_precipitation_mm"), f"{label}.raw_precipitation_mm", 0.0, 1000.0
    )
    rain_sources = _sources(record.get("precipitation_source_ids"), f"{label}.precipitation_source_ids")
    rain_bound = record.get("effective_rainfall_bound_mm")
    if rain_bound is None:
        rain_min, rain_max = 0.0, raw_rain
        effective_rain_sources = rain_sources + ["RAW_PRECIPITATION_ZERO_TO_RAW_BOUND"]
        rain_basis = ["MODEL_ESTIMATE_BOUND"]
    else:
        rain_min, rain_max, effective_rain_sources = _range(
            rain_bound, f"{label}.effective_rainfall_bound_mm", 0.0, 1000.0
        )
        if rain_max > raw_rain + 1e-9:
            raise HistoricalSpinupError(
                f"{label}.effective_rainfall_bound_mm cannot exceed raw precipitation."
            )
        rain_basis = rain_bound.get("quantity_bases", ["SEPARATELY_SOURCED_BOUND"])
        if not isinstance(rain_basis, list) or any(
            not isinstance(item, str) or not item.strip() for item in rain_basis
        ):
            raise HistoricalSpinupError(f"{label}.effective_rainfall_bound_mm.quantity_bases is invalid.")

    irrigation = record.get("net_irrigation_bound_mm")
    if irrigation is None:
        irrigation_min, irrigation_max = 0.0, taw_max
        irrigation_sources = ["IRRIGATION_HISTORY_INCOMPLETE_FULL_TAW_BOUND"]
        irrigation_basis = ["UNLOGGED_IRRIGATION_UNKNOWN_NOT_ZERO"]
        irrigation_unknown = True
    else:
        irrigation_min, irrigation_max, irrigation_sources = _range(
            irrigation, f"{label}.net_irrigation_bound_mm", 0.0, 2000.0
        )
        irrigation_basis = irrigation.get("quantity_bases", ["SEPARATELY_SOURCED_BOUND"])
        if not isinstance(irrigation_basis, list) or any(
            not isinstance(item, str) or not item.strip() for item in irrigation_basis
        ):
            raise HistoricalSpinupError(f"{label}.net_irrigation_bound_mm.quantity_bases is invalid.")
        if irrigation_max > taw_max + 1e-9:
            raise HistoricalSpinupError(
                f"{label}.net_irrigation_bound_mm cannot exceed daily maximum TAW."
            )
        irrigation_unknown = any(
            item in {"ESTIMATED", "NOT_QUANTIFIED", "UNLOGGED_IRRIGATION_UNKNOWN_NOT_ZERO"}
            for item in irrigation_basis
        )

    return {
        "date": record_date.isoformat(),
        "et0_mm_day": et0,
        "et0_source_ids": et0_sources,
        "kc_min": kc_min, "kc_max": kc_max, "kc_source_ids": kc_sources,
        "p_min": p_min, "p_max": p_max, "p_source_ids": p_sources,
        "taw_min": taw_min, "taw_max": taw_max, "taw_source_ids": taw_sources,
        "root_min": root_min, "root_max": root_max, "root_source_ids": root_sources,
        "raw_precipitation_mm": raw_rain,
        "effective_rain_min": rain_min, "effective_rain_max": rain_max,
        "effective_rain_source_ids": effective_rain_sources,
        "effective_rain_quantity_bases": rain_basis,
        "irrigation_min": irrigation_min, "irrigation_max": irrigation_max,
        "irrigation_source_ids": irrigation_sources,
        "irrigation_quantity_bases": irrigation_basis,
        "irrigation_unknown": irrigation_unknown,
    }


def replay_historical_root_zone_balance(
    *,
    crop_code: str,
    planting_date_iso: str,
    assessment_date: date,
    daily_records: list[dict],
    initial_depletion_range_mm: dict | None = None,
    max_daily_scenarios: int = MAX_DAILY_SCENARIOS,
) -> dict:
    """Replay daily depletion bounds from planting date through assessment date.

    Every day must have qualified ET0, Kc, p, root-depth and TAW ranges.
    Effective rainfall defaults to [0, raw precipitation]. Missing or
    incomplete irrigation logs default to [0, daily maximum TAW], not zero.
    Root-zone expansion adds an explicitly unknown depletion envelope for the
    newly explored soil. The result is never an irrigation instruction.
    """
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise HistoricalSpinupError("crop_code is required.")
    if not isinstance(assessment_date, date):
        raise HistoricalSpinupError("assessment_date must be a calendar date.")
    if isinstance(assessment_date, __import__("datetime").datetime):
        raise HistoricalSpinupError("assessment_date must not include a time.")
    planting_day = _date(planting_date_iso, "planting_date_iso")
    if planting_day > assessment_date:
        raise HistoricalSpinupError("planting_date_iso cannot be after assessment_date.")
    day_count = (assessment_date - planting_day).days + 1
    if not 1 <= day_count <= MAX_REPLAY_DAYS:
        raise HistoricalSpinupError(f"Replay must contain 1 to {MAX_REPLAY_DAYS} calendar days.")
    if not isinstance(daily_records, list) or len(daily_records) != day_count:
        raise HistoricalSpinupError("daily_records must cover every day from planting_date through assessment_date.")
    if (isinstance(max_daily_scenarios, bool) or not isinstance(max_daily_scenarios, int)
            or not 1 <= max_daily_scenarios <= MAX_DAILY_SCENARIOS):
        raise HistoricalSpinupError(f"max_daily_scenarios must be from 1 to {MAX_DAILY_SCENARIOS}.")

    records = []
    previous_root = None
    for index, item in enumerate(daily_records):
        record = _daily_record(item, index, planting_day + timedelta(days=index), previous_root)
        previous_root = (
            record["root_min"], record["root_max"], record["taw_min"], record["taw_max"]
        )
        records.append(record)

    first = records[0]
    if initial_depletion_range_mm is None:
        depletion_min, depletion_max = 0.0, first["taw_max"]
        initial_sources = ["UNINITIALIZED_PLANTING_STATE_FULL_TAW_BOUND"]
        initial_state_known = False
    else:
        depletion_min, depletion_max, initial_sources = _range(
            initial_depletion_range_mm, "initial_depletion_range_mm", 0.0, 2000.0
        )
        if depletion_max > first["taw_min"] + 1e-9:
            raise HistoricalSpinupError(
                "Initial depletion maximum cannot exceed the minimum planting-day TAW."
            )
        initial_state_known = True

    previous_taw_min = first["taw_min"]
    previous_taw_max = first["taw_max"]
    daily_results = []
    total_excluded = 0
    operation_history_incomplete_days = 0
    source_ids_used = set(initial_sources)

    for record in records:
        # Newly explored soil has an unknown water state. Preserve the old
        # depletion lower bound and expand only the upper bound by the largest
        # possible additional root-zone capacity.
        added_capacity_max = max(0.0, record["taw_max"] - previous_taw_min)
        day_depletion_min = min(depletion_min, record["taw_max"])
        day_depletion_max = min(record["taw_max"], depletion_max + added_capacity_max)
        if day_depletion_min > day_depletion_max:
            raise HistoricalSpinupError("Root-zone expansion produced an invalid depletion envelope.")

        taw_values = _grid((record["taw_min"], record["taw_max"]))
        depletion_values = _grid((day_depletion_min, day_depletion_max))
        kc_values = _grid((record["kc_min"], record["kc_max"]))
        p_values = _grid((record["p_min"], record["p_max"]))
        rain_values = _grid((record["effective_rain_min"], record["effective_rain_max"]))
        irrigation_values = _grid((record["irrigation_min"], record["irrigation_max"]))
        scenario_count = math.prod(map(len, (
            taw_values, depletion_values, kc_values, p_values, rain_values, irrigation_values
        )))
        if scenario_count > max_daily_scenarios:
            raise HistoricalSpinupError(
                f"Daily sensitivity grid has {scenario_count} scenarios; limit is {max_daily_scenarios}."
            )

        end_depletions = []
        raw_values = []
        etc_values = []
        excluded = 0
        for taw, depletion, kc, p_at_five, effective_rain, irrigation in itertools.product(
            taw_values, depletion_values, kc_values, p_values, rain_values, irrigation_values
        ):
            if depletion > taw + 1e-9:
                excluded += 1
                continue
            etc_potential = record["et0_mm_day"] * kc
            p_adjusted = min(0.8, max(0.1, p_at_five + 0.04 * (5.0 - etc_potential)))
            raw_available = p_adjusted * taw
            if depletion <= raw_available:
                ks = 1.0
            else:
                denominator = (1.0 - p_adjusted) * taw
                ks = 0.0 if denominator <= 0 else min(
                    1.0, max(0.0, (taw - depletion) / denominator)
                )
            water_available = max(0.0, taw - depletion + effective_rain + irrigation)
            etc_actual = min(ks * etc_potential, water_available)
            next_depletion = min(
                taw, max(0.0, depletion + etc_actual - effective_rain - irrigation)
            )
            end_depletions.append(next_depletion)
            raw_values.append(raw_available)
            etc_values.append(etc_actual)

        if not end_depletions:
            raise HistoricalSpinupError(
                f"No physically valid scenarios remain on {record['date']}."
            )
        total_excluded += excluded
        depletion_min = min(end_depletions)
        depletion_max = max(end_depletions)
        previous_taw_min = record["taw_min"]
        previous_taw_max = record["taw_max"]

        for key in (
            "et0_source_ids", "kc_source_ids", "p_source_ids", "taw_source_ids",
            "root_source_ids", "effective_rain_source_ids", "irrigation_source_ids",
        ):
            source_ids_used.update(record[key])
        if record["irrigation_unknown"]:
            operation_history_incomplete_days += 1

        daily_results.append({
            "date": record["date"],
            "root_depth_range_m": {
                "minimum": record["root_min"], "maximum": record["root_max"],
                "source_ids": record["root_source_ids"],
            },
            "total_available_water_range_mm": {
                "minimum": record["taw_min"], "maximum": record["taw_max"],
                "source_ids": record["taw_source_ids"],
            },
            "depletion_range_mm": {
                "minimum": round(depletion_min, 4), "maximum": round(depletion_max, 4),
            },
            "readily_available_water_sensitivity_range_mm": {
                "minimum": round(min(raw_values), 4), "maximum": round(max(raw_values), 4),
            },
            "actual_crop_et_sensitivity_range_mm": {
                "minimum": round(min(etc_values), 4), "maximum": round(max(etc_values), 4),
            },
            "effective_rainfall_bound_mm": {
                "minimum": record["effective_rain_min"], "maximum": record["effective_rain_max"],
                "source_ids": record["effective_rain_source_ids"],
                "quantity_bases": record["effective_rain_quantity_bases"],
            },
            "net_irrigation_bound_mm": {
                "minimum": record["irrigation_min"], "maximum": record["irrigation_max"],
                "source_ids": record["irrigation_source_ids"],
                "quantity_bases": record["irrigation_quantity_bases"],
            },
            "valid_scenario_count": len(end_depletions),
            "excluded_scenario_count": excluded,
            "root_zone_expansion_uncertainty_added_mm": round(added_capacity_max, 4),
        })

    return {
        "status": "HISTORICAL_BOUNDED_REPLAY_COMPLETE",
        "method": "DAILY_FAO56_KS_ROOT_ZONE_DEPLETION_OUTER_SENSITIVITY_GRID",
        "crop_code": crop_code,
        "planting_date": planting_day.isoformat(),
        "state_date": assessment_date.isoformat(),
        "day_count": day_count,
        "initial_state_known": initial_state_known,
        "initial_depletion_range_mm": {
            "minimum": initial_depletion_range_mm["min"] if initial_state_known else 0.0,
            "maximum": initial_depletion_range_mm["max"] if initial_state_known else first["taw_max"],
            "source_ids": initial_sources,
        },
        "current_depletion_range_mm": {
            "minimum": round(depletion_min, 4),
            "maximum": round(depletion_max, 4),
        },
        "current_total_available_water_range_mm": {
            "minimum": records[-1]["taw_min"],
            "maximum": records[-1]["taw_max"],
            "source_ids": records[-1]["taw_source_ids"],
        },
        "daily": daily_results,
        "scenario_semantics": "DETERMINISTIC_OUTER_SENSITIVITY_ENVELOPE_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
        "excluded_scenario_count": total_excluded,
        "operation_history_incomplete_days": operation_history_incomplete_days,
        "source_ids_used": sorted(source_ids_used),
        "operational_recommendation_allowed": False,
        "irrigation_instruction": None,
        "limitations": [
            "Daily root-depth and TAW ranges must be supplied from qualified crop-stage and soil evidence; this engine does not infer them.",
            "Unknown planting-day soil-water state is bounded from zero to planting-day TAW; it is not assumed to be field capacity.",
            "Newly explored root-zone soil is assigned an unknown depletion envelope from zero to its maximum added capacity.",
            "Missing irrigation history is bounded from zero to daily maximum TAW; it is not interpreted as zero irrigation.",
            "Effective rainfall is bounded from zero to raw precipitation unless a separately sourced bound is supplied.",
            "Daily scenario extrema are deterministic sensitivity bounds, not probabilities or statistical confidence intervals.",
            "ERA5 reanalysis, satellite products, and model-derived soil references are not field measurements.",
            "This replay does not resolve runoff, drainage, capillary rise, salinity, layered uptake, partial wetting, or local irrigation efficiency.",
            "The output is not field validated and cannot independently authorize irrigation.",
        ],
    }
