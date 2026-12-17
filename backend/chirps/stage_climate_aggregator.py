"""Aggregate stage-period climate means from validated historical daily reanalysis.

This is deliberately separate from short-horizon forecasts. FAO-56 Kc
adjustment requires representative mean wind and daily minimum RH over the
relevant crop stage; partial-stage means are labelled provisional and are
never passed off as complete stage climatology.
"""
from __future__ import annotations

from datetime import date, datetime
import math


class StageClimateAggregationError(ValueError):
    """Invalid stage window or historical climate evidence."""


def _iso_date(value, label):
    if not isinstance(value, str):
        raise StageClimateAggregationError(f"{label} must be an ISO date string.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise StageClimateAggregationError(f"{label} must use YYYY-MM-DD.") from exc


def _daily_value(record, key, minimum, maximum, label):
    value = record.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        raise StageClimateAggregationError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise StageClimateAggregationError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise StageClimateAggregationError(f"{label} is outside its valid range.")
    return result


def aggregate_stage_climate(
    stage_window: dict | None,
    historical_weather: dict | None,
    assessment_date: date,
) -> dict:
    """Aggregate ERA5 daily RHmin and mean 10 m wind over one crop stage.

    Complete means are exposed only after the entire resolved stage window is
    covered by valid historical records. While the stage is in progress, a
    stage-to-date mean may be reported as provisional, never as a completed
    stage mean.
    """
    if not isinstance(assessment_date, date) or isinstance(assessment_date, datetime):
        raise StageClimateAggregationError("assessment_date must be a calendar date.")
    base = {
        "status": "UNAVAILABLE",
        "stage_code": None,
        "stage_period": None,
        "stage_mean_inputs": None,
        "provisional_stage_to_date_means": None,
        "operational_use_allowed": False,
    }
    if not isinstance(stage_window, dict):
        return {**base, "reason": "CROP_STAGE_WINDOW_UNAVAILABLE"}
    if stage_window.get("status") not in {"RESOLVED", "END_DATE_RANGE"}:
        return {**base, "reason": "CROP_STAGE_WINDOW_NOT_UNAMBIGUOUS"}
    stage_code = stage_window.get("resolved_stage_code")
    if stage_code not in {"MID_SEASON", "LATE_SEASON"}:
        return {
            **base,
            "status": "NOT_APPLICABLE",
            "stage_code": stage_code,
            "reason": "FAO56_CLIMATE_KC_ADJUSTMENT_ONLY_APPLIES_TO_MID_OR_LATE_STAGE",
        }
    if not isinstance(historical_weather, dict):
        return {**base, "stage_code": stage_code, "reason": "HISTORICAL_WEATHER_UNAVAILABLE"}
    if (
        historical_weather.get("source_id") != "open_meteo_era5_seamless_reanalysis"
        or historical_weather.get("evidence_class") != "MODEL_ESTIMATE"
        or historical_weather.get("data_kind") != "REANALYSIS_NOT_FIELD_OBSERVATION"
        or historical_weather.get("operational_use_allowed") is not False
        or historical_weather.get("timezone_match") is not True
        or historical_weather.get("coordinates_match") is not True
    ):
        return {
            **base,
            "stage_code": stage_code,
            "reason": "HISTORICAL_WEATHER_PROVENANCE_NOT_USABLE",
        }

    start = _iso_date(stage_window.get("start_date"), "stage_window.start_date")
    end_range = stage_window.get("end_date_range")
    if not isinstance(end_range, dict):
        raise StageClimateAggregationError("stage_window.end_date_range is required.")
    end_min = _iso_date(end_range.get("minimum"), "stage_window.end_date_range.minimum")
    end_max = _iso_date(end_range.get("maximum"), "stage_window.end_date_range.maximum")
    if start > end_min or end_min > end_max:
        raise StageClimateAggregationError("Crop stage window dates are inconsistent.")
    if start > assessment_date:
        return {
            **base,
            "stage_code": stage_code,
            "reason": "CROP_STAGE_HAS_NOT_STARTED",
        }

    date_window = historical_weather.get("date_window") or {}
    history_end = _iso_date(date_window.get("end_date"), "historical_weather.date_window.end_date")
    if history_end > assessment_date:
        raise StageClimateAggregationError("Historical weather cannot extend beyond assessment_date.")
    observed_end = min(assessment_date, end_max, history_end)
    if observed_end < start:
        return {
            **base,
            "stage_code": stage_code,
            "reason": "NO_HISTORICAL_RECORDS_WITHIN_CURRENT_STAGE",
            "stage_period": {
                "start_date": start.isoformat(),
                "end_date": end_max.isoformat(),
            },
        }

    records = historical_weather.get("daily_records")
    if not isinstance(records, list):
        raise StageClimateAggregationError("Historical daily_records must be a list.")
    by_date = {}
    ordered_dates = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise StageClimateAggregationError(f"daily_records[{index}] must be an object.")
        record_date = _iso_date(record.get("date"), f"daily_records[{index}].date")
        if record_date in by_date:
            raise StageClimateAggregationError("Historical daily records contain duplicate dates.")
        ordered_dates.append(record_date)
        by_date[record_date] = record

    if ordered_dates != sorted(ordered_dates):
        raise StageClimateAggregationError("Historical daily records must be ordered.")
    expected_dates = []
    current = start
    while current <= observed_end:
        expected_dates.append(current)
        current = date.fromordinal(current.toordinal() + 1)

    valid_humidity = []
    valid_wind = []
    missing_dates = []
    for day in expected_dates:
        record = by_date.get(day)
        if record is None or record.get("climate_adjustment_inputs_available") is not True:
            missing_dates.append(day.isoformat())
            continue
        humidity = _daily_value(
            record,
            "relative_humidity_2m_min_percent",
            0.0,
            100.0,
            f"{day}.relative_humidity_2m_min_percent",
        )
        wind = _daily_value(
            record,
            "wind_speed_10m_mean_m_s",
            0.0,
            100.0,
            f"{day}.wind_speed_10m_mean_m_s",
        )
        if humidity is None or wind is None:
            missing_dates.append(day.isoformat())
            continue
        valid_humidity.append(humidity)
        valid_wind.append(wind)

    expected_count = len(expected_dates)
    valid_count = len(valid_humidity)
    coverage = valid_count / expected_count if expected_count else 0.0
    stage_complete = observed_end >= end_max and assessment_date >= end_max

    def means():
        return {
            "relative_humidity_2m_min_stage_mean_percent": round(
                sum(valid_humidity) / valid_count, 4
            ),
            "wind_speed_10m_mean_stage_mean_m_s": round(
                sum(valid_wind) / valid_count, 4
            ),
            "valid_day_count": valid_count,
            "units": {
                "relative_humidity_2m_min_stage_mean_percent": "%",
                "wind_speed_10m_mean_stage_mean_m_s": "m/s",
            },
        }

    common = {
        "stage_code": stage_code,
        "stage_period": {
            "start_date": start.isoformat(),
            "published_end_date_range": {
                "minimum": end_min.isoformat(),
                "maximum": end_max.isoformat(),
            },
            "observed_through_date": observed_end.isoformat(),
            "expected_observed_day_count": expected_count,
            "valid_day_count": valid_count,
            "coverage_fraction": round(coverage, 6),
        },
        "source_id": historical_weather.get("source_id"),
        "evidence_class": "MODEL_ESTIMATE",
        "attribution": historical_weather.get("attribution"),
        "data_license": historical_weather.get("data_license"),
        "grid_cell": historical_weather.get("grid_cell"),
        "daily_climate_variables": [
            "relative_humidity_2m_min_percent",
            "wind_speed_10m_mean_m_s",
        ],
        "missing_or_partial_dates": missing_dates,
        "input_ranges_are_statistical_confidence_intervals": False,
        "operational_use_allowed": False,
    }
    if valid_count == 0:
        return {
            **base,
            **common,
            "status": "NO_VALID_STAGE_CLIMATE_DAYS",
            "reason": "NO_COMPLETE_DAILY_RHMIN_AND_WIND_RECORDS",
        }
    if missing_dates:
        return {
            **base,
            **common,
            "status": "INCOMPLETE_STAGE_CLIMATE_COVERAGE",
            "reason": "ONE_OR_MORE_DAYS_MISSING_OR_PARTIAL",
            "provisional_stage_to_date_means": None,
        }
    if stage_complete:
        return {
            **base,
            **common,
            "status": "COMPLETE_STAGE_PERIOD",
            "stage_mean_inputs": means(),
            "reason": None,
        }
    return {
        **base,
        **common,
        "status": "PROVISIONAL_STAGE_TO_DATE",
        "provisional_stage_to_date_means": means(),
        "reason": "CURRENT_STAGE_HAS_NOT_FINISHED_OR_HISTORICAL_PUBLICATION_LAG_REMAINS",
    }
