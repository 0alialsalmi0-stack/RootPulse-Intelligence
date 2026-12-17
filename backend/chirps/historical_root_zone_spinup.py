"""Historical, provenance-aware root-zone water-balance replay.

The model propagates conservative daily intervals. It is not a probability
model, field measurement, or irrigation controller. The caller must supply
qualified daily crop-coefficient and stage-specific root-zone capacity ranges.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

MAX_REPLAY_DAYS = 366
COMPLETE_IRRIGATION_BASES = {
    "COMPLETE_LOG_CONFIRMED_NONE",
    "MEASURED_NET_IRRIGATION_COMPLETE_DAY",
}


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
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.strip() for item in value)
    ):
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


def _date(value: Any, label: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalSpinupError(f"{label} must use YYYY-MM-DD.") from exc
    if parsed.isoformat() != value:
        raise HistoricalSpinupError(f"{label} must use canonical YYYY-MM-DD.")
    return parsed


def _daily_record(
    record: Any,
    index: int,
    expected: date,
    previous_root: tuple[float, float, float, float] | None,
) -> dict:
    label = f"daily_records[{index}]"
    if not isinstance(record, dict):
        raise HistoricalSpinupError(f"{label} must be an object.")
    record_date = _date(record.get("date"), f"{label}.date")
    if record_date != expected:
        raise HistoricalSpinupError(
            "Daily replay records must be consecutive from planting_date through assessment_date."
        )

    et0 = _finite(record.get("et0_mm_day"), f"{label}.et0_mm_day", 0.0, 25.0)
    et0_sources = _sources(record.get("et0_source_ids"), f"{label}.et0_source_ids")
    kc_min, kc_max, kc_sources = _range(
        record.get("kc_range"), f"{label}.kc_range", 0.0, 2.5
    )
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
    rain_sources = _sources(
        record.get("precipitation_source_ids"), f"{label}.precipitation_source_ids"
    )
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
            raise HistoricalSpinupError(
                f"{label}.effective_rainfall_bound_mm.quantity_bases is invalid."
            )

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
            raise HistoricalSpinupError(
                f"{label}.net_irrigation_bound_mm.quantity_bases is invalid."
            )
        if irrigation_max > taw_max + 1e-9:
            raise HistoricalSpinupError(
                f"{label}.net_irrigation_bound_mm cannot exceed daily maximum TAW."
            )
        irrigation_unknown = not set(irrigation_basis).issubset(COMPLETE_IRRIGATION_BASES)
        if irrigation_unknown:
            # A partial or estimated log cannot cap the day's total irrigation.
            # Retain its lower bound, but widen the upper bound to the physical
            # maximum capacity rather than silently treating the log as complete.
            irrigation_max = taw_max

    return {
        "date": record_date.isoformat(),
        "et0_mm_day": et0,
        "et0_source_ids": et0_sources,
        "kc_min": kc_min,
        "kc_max": kc_max,
        "kc_source_ids": kc_sources,
        "p_min": p_min,
        "p_max": p_max,
        "p_source_ids": p_sources,
        "taw_min": taw_min,
        "taw_max": taw_max,
        "taw_source_ids": taw_sources,
        "root_min": root_min,
        "root_max": root_max,
        "root_source_ids": root_sources,
        "raw_precipitation_mm": raw_rain,
        "effective_rain_min": rain_min,
        "effective_rain_max": rain_max,
        "effective_rain_source_ids": effective_rain_sources,
        "effective_rain_quantity_bases": rain_basis,
        "irrigation_min": irrigation_min,
        "irrigation_max": irrigation_max,
        "irrigation_source_ids": irrigation_sources,
        "irrigation_quantity_bases": irrigation_basis,
        "irrigation_unknown": irrigation_unknown,
    }


def _ks(depletion: float, taw: float, p: float) -> float:
    if depletion <= p * taw:
        return 1.0
    denominator = (1.0 - p) * taw
    if denominator <= 0:
        return 0.0
    return min(1.0, max(0.0, (taw - depletion) / denominator))


def replay_historical_root_zone_balance(
    *,
    crop_code: str,
    planting_date_iso: str,
    assessment_date: date,
    daily_records: list[dict],
    initial_depletion_range_mm: dict | None = None,
) -> dict:
    """Replay conservative daily depletion intervals from planting through assessment.

    Every day must have qualified ET0, Kc, p, root-depth and TAW ranges.
    Effective rainfall defaults to [0, raw precipitation]. Missing or
    incomplete irrigation logs default to [0, daily maximum TAW], not zero.
    Root-zone expansion adds unknown depletion capacity for newly explored soil.
    """
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise HistoricalSpinupError("crop_code is required.")
    if not isinstance(assessment_date, date) or isinstance(assessment_date, datetime):
        raise HistoricalSpinupError("assessment_date must be a calendar date without a time.")
    planting_day = _date(planting_date_iso, "planting_date_iso")
    if planting_day > assessment_date:
        raise HistoricalSpinupError("planting_date_iso cannot be after assessment_date.")
    day_count = (assessment_date - planting_day).days + 1
    if not 1 <= day_count <= MAX_REPLAY_DAYS:
        raise HistoricalSpinupError(f"Replay must contain 1 to {MAX_REPLAY_DAYS} calendar days.")
    if not isinstance(daily_records, list) or len(daily_records) != day_count:
        raise HistoricalSpinupError(
            "daily_records must cover every day from planting_date through assessment_date."
        )

    records = []
    previous_root = None
    for index, item in enumerate(daily_records):
        record = _daily_record(item, index, planting_day + timedelta(days=index), previous_root)
        previous_root = (
            record["root_min"],
            record["root_max"],
            record["taw_min"],
            record["taw_max"],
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

    initial_depletion_min = depletion_min
    initial_depletion_max = depletion_max
    previous_taw_max = first["taw_max"]
    daily_results = []
    operation_history_incomplete_days = 0
    source_ids_used = set(initial_sources)

    for record in records:
        # New root-zone capacity has an unknown water state. Keep the previous
        # lower depletion bound and widen the upper bound by the maximum TAW
        # increase; do not assume the newly explored layer is at field capacity.
        added_capacity_max = max(0.0, record["taw_max"] - previous_taw_max)
        day_depletion_min = min(depletion_min, record["taw_max"])
        day_depletion_max = min(record["taw_max"], depletion_max + added_capacity_max)
        if day_depletion_min > day_depletion_max:
            raise HistoricalSpinupError(
                "Root-zone expansion produced an invalid depletion interval."
            )

        taw_min, taw_max = record["taw_min"], record["taw_max"]
        etc_min = record["et0_mm_day"] * record["kc_min"]
        etc_max = record["et0_mm_day"] * record["kc_max"]
        p_adjusted_min = min(0.8, max(0.1, record["p_min"] + 0.04 * (5.0 - etc_max)))
        p_adjusted_max = min(0.8, max(0.1, record["p_max"] + 0.04 * (5.0 - etc_min)))

        # Ks decreases with depletion and increases with TAW and p. These
        # monotone endpoint evaluations bound Ks over the input intervals.
        ks_min = (
            0.0
            if day_depletion_max >= taw_min
            else _ks(day_depletion_max, taw_min, p_adjusted_min)
        )
        ks_max = (
            0.0
            if day_depletion_min >= taw_max
            else _ks(day_depletion_min, taw_max, p_adjusted_max)
        )

        available_min = max(
            0.0,
            taw_min - day_depletion_max
            + record["effective_rain_min"]
            + record["irrigation_min"],
        )
        available_max = max(
            0.0,
            taw_max - day_depletion_min
            + record["effective_rain_max"]
            + record["irrigation_max"],
        )
        etc_actual_min = min(ks_min * etc_min, available_min)
        etc_actual_max = min(ks_max * etc_max, available_max)

        depletion_raw_min = (
            day_depletion_min + etc_actual_min
            - record["effective_rain_max"] - record["irrigation_max"]
        )
        depletion_raw_max = (
            day_depletion_max + etc_actual_max
            - record["effective_rain_min"] - record["irrigation_min"]
        )
        depletion_min = max(0.0, min(taw_min, depletion_raw_min))
        depletion_max = min(taw_max, max(0.0, depletion_raw_max))
        if depletion_min > depletion_max:
            raise HistoricalSpinupError(
                f"Interval propagation failed on {record['date']}."
            )
        previous_taw_max = record["taw_max"]

        for key in (
            "et0_source_ids",
            "kc_source_ids",
            "p_source_ids",
            "taw_source_ids",
            "root_source_ids",
            "effective_rain_source_ids",
            "irrigation_source_ids",
        ):
            source_ids_used.update(record[key])
        if record["irrigation_unknown"]:
            operation_history_incomplete_days += 1

        daily_results.append({
            "date": record["date"],
            "root_depth_range_m": {
                "minimum": record["root_min"],
                "maximum": record["root_max"],
                "source_ids": record["root_source_ids"],
            },
            "total_available_water_range_mm": {
                "minimum": taw_min,
                "maximum": taw_max,
                "source_ids": record["taw_source_ids"],
            },
            "depletion_range_mm": {
                "minimum": round(depletion_min, 4),
                "maximum": round(depletion_max, 4),
            },
            "readily_available_water_sensitivity_range_mm": {
                "minimum": round(p_adjusted_min * taw_min, 4),
                "maximum": round(p_adjusted_max * taw_max, 4),
            },
            "actual_crop_et_sensitivity_range_mm": {
                "minimum": round(etc_actual_min, 4),
                "maximum": round(etc_actual_max, 4),
            },
            "effective_rainfall_bound_mm": {
                "minimum": record["effective_rain_min"],
                "maximum": record["effective_rain_max"],
                "source_ids": record["effective_rain_source_ids"],
                "quantity_bases": record["effective_rain_quantity_bases"],
            },
            "net_irrigation_bound_mm": {
                "minimum": record["irrigation_min"],
                "maximum": record["irrigation_max"],
                "source_ids": record["irrigation_source_ids"],
                "quantity_bases": record["irrigation_quantity_bases"],
            },
            "root_zone_expansion_uncertainty_added_mm": round(added_capacity_max, 4),
        })

    return {
        "status": "HISTORICAL_BOUNDED_REPLAY_COMPLETE",
        "method": "DAILY_FAO56_KS_CONSERVATIVE_INTERVAL_PROPAGATION",
        "crop_code": crop_code,
        "planting_date": planting_day.isoformat(),
        "state_date": assessment_date.isoformat(),
        "day_count": day_count,
        "initial_state_known": initial_state_known,
        "initial_depletion_range_mm": {
            "minimum": initial_depletion_min,
            "maximum": initial_depletion_max,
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
        "interval_semantics": "CONSERVATIVE_INTERVAL_ENVELOPE_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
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
            "Interval propagation is conservative and may widen uncertainty; it is not a probability or statistical confidence interval.",
            "ERA5 reanalysis, satellite products, and model-derived soil references are not field measurements.",
            "This replay does not resolve runoff, drainage, capillary rise, salinity, layered uptake, partial wetting, or local irrigation efficiency.",
            "The output is not field validated and cannot independently authorize irrigation.",
        ],
    }
