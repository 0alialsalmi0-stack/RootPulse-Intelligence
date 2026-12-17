from datetime import date

import pytest

from chirps.historical_root_zone_spinup import (
    HistoricalSpinupError,
    replay_historical_root_zone_balance,
)


def day_record(day, *, root=(0.2, 0.2), taw=(100.0, 100.0), rain=0.0):
    return {
        "date": day,
        "et0_mm_day": 5.0,
        "et0_source_ids": ["era5-et0"],
        "kc_range": {"min": 1.0, "max": 1.0, "source_ids": ["crop-kc-reference"]},
        "p_at_et0_5_range": {"min": 0.5, "max": 0.5, "source_ids": ["fao-p-reference"]},
        "root_depth_range_m": {"min": root[0], "max": root[1], "source_ids": ["stage-root-depth-reference"]},
        "taw_range_mm": {"min": taw[0], "max": taw[1], "source_ids": ["soil-capacity-envelope"]},
        "raw_precipitation_mm": rain,
        "precipitation_source_ids": ["era5-precipitation"],
        "net_irrigation_bound_mm": {
            "min": 0.0, "max": 0.0,
            "source_ids": ["complete-operation-log-day"],
            "quantity_bases": ["COMPLETE_LOG_CONFIRMED_NONE"],
        },
    }


def replay(records, **kwargs):
    return replay_historical_root_zone_balance(
        crop_code="WHEAT",
        planting_date_iso="2026-01-01",
        assessment_date=date(2026, 1, len(records)),
        daily_records=records,
        **kwargs,
    )


def test_replays_complete_daily_sequence_and_never_releases_irrigation_instruction():
    records = [
        day_record("2026-01-01"),
        day_record("2026-01-02"),
        day_record("2026-01-03"),
    ]
    result = replay(records)

    assert result["status"] == "HISTORICAL_BOUNDED_REPLAY_COMPLETE"
    assert result["day_count"] == 3
    assert result["state_date"] == "2026-01-03"
    assert result["initial_state_known"] is False
    assert result["initial_depletion_range_mm"] == {
        "minimum": 0.0,
        "maximum": 100.0,
        "source_ids": ["UNINITIALIZED_PLANTING_STATE_FULL_TAW_BOUND"],
    }
    assert len(result["daily"]) == 3
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_instruction"] is None


def test_fao56_daily_balance_matches_unstressed_reference_case():
    record = day_record("2026-01-01")
    result = replay(
        [record],
        initial_depletion_range_mm={
            "min": 0.0, "max": 0.0, "source_ids": ["known-initial-state"]
        },
    )

    assert result["current_depletion_range_mm"] == {
        "minimum": 5.0, "maximum": 5.0
    }
    assert result["daily"][0]["actual_crop_et_sensitivity_range_mm"] == {
        "minimum": 5.0, "maximum": 5.0
    }


def test_fao56_daily_balance_applies_water_stress_when_depletion_exceeds_raw():
    record = day_record("2026-01-01")
    result = replay(
        [record],
        initial_depletion_range_mm={
            "min": 80.0, "max": 80.0, "source_ids": ["known-initial-state"]
        },
    )

    assert result["current_depletion_range_mm"] == {
        "minimum": 82.0, "maximum": 82.0
    }
    assert result["daily"][0]["actual_crop_et_sensitivity_range_mm"] == {
        "minimum": 2.0, "maximum": 2.0
    }


def test_root_zone_growth_adds_unknown_capacity_once_and_does_not_repeat_static_range_width():
    records = [
        day_record("2026-01-01", root=(0.2, 0.2), taw=(100, 120)),
        day_record("2026-01-02", root=(0.3, 0.3), taw=(150, 170)),
        day_record("2026-01-03", root=(0.4, 0.4), taw=(200, 220)),
    ]
    result = replay(records)

    assert [row["root_zone_expansion_uncertainty_added_mm"] for row in result["daily"]] == [
        0.0, 50.0, 50.0
    ]
    assert result["daily"][0]["depletion_range_mm"]["maximum"] <= 120
    assert result["current_depletion_range_mm"]["maximum"] <= 220


def test_missing_irrigation_log_is_unknown_not_assumed_zero():
    records = [day_record("2026-01-01")]
    del records[0]["net_irrigation_bound_mm"]

    result = replay(records)

    irrigation = result["daily"][0]["net_irrigation_bound_mm"]
    assert irrigation["minimum"] == 0.0
    assert irrigation["maximum"] == 100.0
    assert irrigation["quantity_bases"] == ["UNLOGGED_IRRIGATION_UNKNOWN_NOT_ZERO"]
    assert result["operation_history_incomplete_days"] == 1


def test_estimated_or_partial_irrigation_log_does_not_cap_total_daily_irrigation():
    record = day_record("2026-01-01")
    record["net_irrigation_bound_mm"] = {
        "min": 0.0, "max": 8.0,
        "source_ids": ["partial-irrigation-log"],
        "quantity_bases": ["ESTIMATED"],
    }

    result = replay([record])

    irrigation = result["daily"][0]["net_irrigation_bound_mm"]
    assert irrigation["minimum"] == 0.0
    assert irrigation["maximum"] == 100.0
    assert result["operation_history_incomplete_days"] == 1


def test_raw_rainfall_is_bounded_zero_to_raw_not_used_as_fully_effective():
    records = [day_record("2026-01-01", rain=12.0)]

    result = replay(records)

    rainfall = result["daily"][0]["effective_rainfall_bound_mm"]
    assert rainfall["minimum"] == 0.0
    assert rainfall["maximum"] == 12.0
    assert "RAW_PRECIPITATION_ZERO_TO_RAW_BOUND" in rainfall["source_ids"]


def test_missing_calendar_day_is_rejected_instead_of_silently_filled():
    records = [
        day_record("2026-01-01"),
        day_record("2026-01-03"),
    ]
    with pytest.raises(HistoricalSpinupError, match="consecutive"):
        replay(records)


def test_root_depth_and_taw_ranges_cannot_shrink():
    records = [
        day_record("2026-01-01", root=(0.3, 0.4), taw=(100, 120)),
        day_record("2026-01-02", root=(0.2, 0.3), taw=(90, 110)),
    ]
    with pytest.raises(HistoricalSpinupError, match="must not shrink"):
        replay(records)


def test_effective_rainfall_cannot_exceed_raw_precipitation():
    record = day_record("2026-01-01", rain=5.0)
    record["effective_rainfall_bound_mm"] = {
        "min": 0.0, "max": 6.0, "source_ids": ["invalid-rain-bound"]
    }
    with pytest.raises(HistoricalSpinupError, match="cannot exceed raw precipitation"):
        replay([record])


def test_all_required_physical_ranges_require_source_provenance():
    record = day_record("2026-01-01")
    record["kc_range"]["source_ids"] = []
    with pytest.raises(HistoricalSpinupError, match="provenance"):
        replay([record])


def test_initial_depletion_cannot_exceed_planting_day_taw():
    with pytest.raises(HistoricalSpinupError, match="cannot exceed"):
        replay(
            [day_record("2026-01-01", taw=(100, 120))],
            initial_depletion_range_mm={
                "min": 0.0, "max": 101.0, "source_ids": ["invalid-initial-state"]
            },
        )


def test_replay_is_limited_to_366_days():
    with pytest.raises(HistoricalSpinupError, match="1 to 366"):
        replay_historical_root_zone_balance(
            crop_code="WHEAT",
            planting_date_iso="2025-01-01",
            assessment_date=date(2026, 1, 2),
            daily_records=[],
        )
