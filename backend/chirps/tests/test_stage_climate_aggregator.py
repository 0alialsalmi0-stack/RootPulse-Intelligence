from datetime import date

import pytest

from stage_climate_aggregator import (
    StageClimateAggregationError,
    aggregate_stage_climate,
)


def stage_window(start="2026-03-12", end="2026-04-20", status="RESOLVED"):
    return {
        "status": status,
        "resolved_stage_code": "MID_SEASON",
        "start_date": start,
        "end_date_range": {"minimum": end, "maximum": end},
    }


def historical(start="2026-03-12", days=3, missing=None):
    from datetime import timedelta

    records = []
    first = date.fromisoformat(start)
    for offset in range(days):
        day = first + timedelta(days=offset)
        if missing == day.isoformat():
            continue
        records.append({
            "date": day.isoformat(),
            "record_status": "COMPLETE",
            "climate_adjustment_inputs_available": True,
            "relative_humidity_2m_min_percent": 30.0 + offset,
            "wind_speed_10m_mean_m_s": 2.0 + offset * 0.1,
        })
    return {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "operational_use_allowed": False,
        "timezone_match": True,
        "coordinates_match": True,
        "date_window": {
            "start_date": start,
            "end_date": (first + timedelta(days=days - 1)).isoformat(),
        },
        "daily_records": records,
    }


def test_complete_stage_period_returns_stage_average_inputs():
    window = stage_window(start="2026-03-12", end="2026-03-14")
    weather = historical(days=3)

    result = aggregate_stage_climate(
        window,
        weather,
        date(2026, 3, 20),
    )

    assert result["status"] == "COMPLETE_STAGE_PERIOD"
    assert result["stage_mean_inputs"]["valid_day_count"] == 3
    assert result["stage_mean_inputs"]["relative_humidity_2m_min_stage_mean_percent"] == 31.0
    assert result["stage_mean_inputs"]["wind_speed_10m_mean_stage_mean_m_s"] == pytest.approx(2.1)
    assert result["operational_use_allowed"] is False


def test_ongoing_stage_exposes_only_provisional_stage_to_date_means():
    window = stage_window(start="2026-03-12", end="2026-04-20")
    weather = historical(days=3)

    result = aggregate_stage_climate(
        window,
        weather,
        date(2026, 3, 20),
    )

    assert result["status"] == "PROVISIONAL_STAGE_TO_DATE"
    assert result["stage_mean_inputs"] is None
    assert result["provisional_stage_to_date_means"]["valid_day_count"] == 3
    assert result["reason"] == "CURRENT_STAGE_HAS_NOT_FINISHED_OR_HISTORICAL_PUBLICATION_LAG_REMAINS"


def test_missing_day_prevents_stage_mean_from_being_reported_as_complete():
    window = stage_window(start="2026-03-12", end="2026-03-14")
    weather = historical(days=3, missing="2026-03-13")

    result = aggregate_stage_climate(
        window,
        weather,
        date(2026, 3, 20),
    )

    assert result["status"] == "INCOMPLETE_STAGE_CLIMATE_COVERAGE"
    assert result["stage_mean_inputs"] is None
    assert result["missing_or_partial_dates"] == ["2026-03-13"]


def test_ambiguous_stage_window_is_not_aggregated():
    window = stage_window(status="UNRESOLVED")
    result = aggregate_stage_climate(
        window,
        historical(days=3),
        date(2026, 3, 20),
    )
    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "CROP_STAGE_WINDOW_NOT_UNAMBIGUOUS"


def test_non_mid_or_late_stage_is_not_adjusted():
    window = stage_window()
    window["resolved_stage_code"] = "DEVELOPMENT"
    result = aggregate_stage_climate(
        window,
        historical(days=3),
        date(2026, 3, 20),
    )
    assert result["status"] == "NOT_APPLICABLE"


def test_wrong_reanalysis_source_or_farm_provenance_is_not_used():
    weather = historical(days=3)
    weather["timezone_match"] = False
    result = aggregate_stage_climate(
        stage_window(end="2026-03-14"),
        weather,
        date(2026, 3, 20),
    )
    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "HISTORICAL_WEATHER_PROVENANCE_NOT_USABLE"


def test_invalid_daily_climate_values_are_rejected():
    weather = historical(days=3)
    weather["daily_records"][0]["relative_humidity_2m_min_percent"] = 120
    with pytest.raises(StageClimateAggregationError, match="valid range"):
        aggregate_stage_climate(
            stage_window(end="2026-03-14"),
            weather,
            date(2026, 3, 20),
        )


def test_duplicate_historical_daily_records_are_rejected():
    weather = historical(days=3)
    weather["daily_records"].append(weather["daily_records"][0])
    with pytest.raises(StageClimateAggregationError, match="duplicate"):
        aggregate_stage_climate(
            stage_window(end="2026-03-14"),
            weather,
            date(2026, 3, 20),
        )


def test_stage_climate_coverage_is_independent_of_precipitation_or_et0_completeness():
    weather = historical(days=3)
    weather["daily_records"][1]["record_status"] = "PARTIAL"

    result = aggregate_stage_climate(
        stage_window(end="2026-03-14"),
        weather,
        date(2026, 3, 20),
    )

    assert result["status"] == "COMPLETE_STAGE_PERIOD"
    assert result["stage_mean_inputs"]["valid_day_count"] == 3
