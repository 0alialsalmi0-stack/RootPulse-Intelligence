from datetime import date

import pytest

from crop_phenology import CropPhenologyError, resolve_crop_phenology


def test_maize_stage_resolves_from_existing_planting_date():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        "2026-12-15",
        date(2027, 1, 5),
    )

    assert result["status"] == "STAGE_RESOLVED"
    assert result["days_after_planting"] == 21
    assert result["possible_stages"] == ["INITIAL"]
    assert result["resolved_stage_code"] == "INITIAL"
    assert result["kc_reference_range"]["min"] == pytest.approx(0.3)
    assert result["kc_reference_range"]["max"] == pytest.approx(0.3)
    assert result["operational_use_allowed"] is False
    assert result["current_effective_root_depth_inferred"] is False


def test_sorghum_stage_uses_arid_region_reference_window():
    result = resolve_crop_phenology(
        "SORGHUM_GRAIN",
        "2026-03-01",
        date(2026, 5, 15),
    )

    assert result["status"] == "STAGE_RESOLVED"
    assert result["possible_stages"] == ["MID_SEASON"]
    assert result["resolved_stage_code"] == "MID_SEASON"
    assert result["kc_reference_range"]["min"] == pytest.approx(1.05)
    assert result["kc_reference_range"]["max"] == pytest.approx(1.05)
    assert result["reference_scenarios"][0]["regional_applicability"] == (
        "GENERAL_ARID_REFERENCE_NOT_YEMEN_LOCAL_VALIDATION"
    )


def test_tomato_development_stage_aggregates_all_management_scenarios():
    result = resolve_crop_phenology(
        "TOMATO",
        "2026-10-01",
        date(2026, 11, 20),
    )

    assert result["status"] == "STAGE_RESOLVED"
    assert result["resolved_stage_code"] == "DEVELOPMENT"
    assert result["management_scenarios_aggregated"] is True
    assert result["management_scenario_count"] == 3
    assert result["kc_reference_range"]["min"] == pytest.approx(0.766667, abs=1e-5)
    assert result["kc_reference_range"]["max"] == pytest.approx(0.783333, abs=1e-5)
    assert result["initial_wetting_frequency_adjustment_pending"] is True


def test_potato_duration_range_returns_ambiguous_stage_instead_of_guessing():
    result = resolve_crop_phenology(
        "POTATO",
        "2026-11-01",
        date(2027, 1, 30),
    )

    assert result["status"] == "STAGE_AMBIGUOUS"
    assert result["resolved_stage_code"] is None
    assert result["possible_stages"] == ["MID_SEASON", "LATE_SEASON"]
    assert result["kc_reference_range"]["min"] < result["kc_reference_range"]["max"]
    assert result["reason"] == "MULTIPLE_REFERENCE_DURATION_SCENARIOS_GIVE_DIFFERENT_STAGES"


def test_missing_planting_date_returns_all_stage_kc_envelope_without_stage_claim():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        None,
        date(2026, 12, 17),
    )

    assert result["status"] == "PLANTING_DATE_MISSING"
    assert result["resolved_stage_code"] is None
    assert result["possible_stages"] == [
        "INITIAL", "DEVELOPMENT", "MID_SEASON", "LATE_SEASON"
    ]
    assert result["kc_reference_range"]["min"] == pytest.approx(0.3)
    assert result["kc_reference_range"]["max"] == pytest.approx(1.2)


def test_wrong_planting_month_does_not_apply_unrelated_stage_scenario():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        "2026-05-15",
        date(2026, 6, 1),
    )

    assert result["status"] == "NO_APPLICABLE_PLANTING_WINDOW"
    assert result["resolved_stage_code"] is None
    assert result["kc_reference_range"] is not None
    assert result["available_reference_scenarios"][0]["planting_months"] == [12, 1]


def test_future_planting_date_is_not_treated_as_current_crop_stage():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        "2027-01-15",
        date(2027, 1, 5),
    )

    assert result["status"] == "NOT_PLANTED"
    assert result["possible_stages"] == []
    assert result["kc_reference_range"] is None


def test_completed_radish_cycle_is_not_given_current_kc():
    result = resolve_crop_phenology(
        "RADISH",
        "2026-11-01",
        date(2026, 12, 30),
    )

    assert result["status"] == "REFERENCE_CYCLE_COMPLETE"
    assert result["possible_stages"] == ["CYCLE_COMPLETE"]
    assert result["kc_reference_range"] is None


def test_perennial_without_supported_annual_stage_scenario_is_not_forced_into_annual_cycle():
    result = resolve_crop_phenology(
        "DATE_PALM",
        "2026-01-01",
        date(2026, 6, 1),
    )

    assert result["status"] == "STAGE_DURATION_REFERENCE_UNAVAILABLE"
    assert result["resolved_stage_code"] is None
    assert result["reason"] == "NO_FAO56_TABLE11_STAGE_DURATION_SCENARIO_FOR_CROP"


def test_invalid_planting_date_is_rejected():
    with pytest.raises(CropPhenologyError, match="YYYY-MM-DD"):
        resolve_crop_phenology(
            "MAIZE_GRAIN",
            "15/12/2026",
            date(2027, 1, 5),
        )

def test_sorghum_preserves_fao56_published_total_stage_sum_conflict():
    conflict = resolve_crop_phenology(
        "SORGHUM_GRAIN",
        "2026-03-01",
        date(2026, 7, 14),
    )
    assert conflict["status"] == "REFERENCE_DURATION_CONFLICT"
    assert conflict["resolved_stage_code"] is None
    assert conflict["reason"] == "FAO56_PUBLISHED_TOTAL_DOES_NOT_MATCH_STAGE_DURATION_SUM"
    scenario = conflict["reference_scenarios"][0]
    assert scenario["stage_duration_sum_days"] == [130]
    assert scenario["total_days"] == {"min": 140, "max": 140}
    assert scenario["published_total_matches_stage_duration_sum"] is False

    completed = resolve_crop_phenology(
        "SORGHUM_GRAIN",
        "2026-03-01",
        date(2026, 7, 24),
    )
    assert completed["status"] == "REFERENCE_CYCLE_COMPLETE"


def test_resolved_crop_stage_includes_exact_calendar_window():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        "2026-12-15",
        date(2027, 1, 5),
    )

    window = result["stage_window"]
    assert window["status"] == "RESOLVED"
    assert window["resolved_stage_code"] == "INITIAL"
    assert window["start_date"] == "2026-12-15"
    assert window["end_date_range"] == {
        "minimum": "2027-01-08",
        "maximum": "2027-01-08",
    }
    assert window["candidate_windows"][0]["duration_days"] == 25


def test_resolved_tomato_development_stage_has_calendar_window():
    result = resolve_crop_phenology(
        "TOMATO",
        "2026-10-01",
        date(2026, 11, 20),
    )

    window = result["stage_window"]
    assert window["status"] == "RESOLVED"
    assert window["resolved_stage_code"] == "DEVELOPMENT"
    assert window["start_date"] == "2026-11-05"
    assert window["end_date_range"] == {
        "minimum": "2026-12-19",
        "maximum": "2026-12-19",
    }


def test_ambiguous_stage_durations_do_not_produce_a_single_stage_window():
    result = resolve_crop_phenology(
        "POTATO",
        "2026-11-01",
        date(2027, 1, 30),
    )

    assert result["status"] == "STAGE_AMBIGUOUS"
    assert result["stage_window"]["status"] == "UNRESOLVED"
    assert result["stage_window"]["start_date"] is None
    assert result["stage_windows_by_code"]["MID_SEASON"]["status"] == "END_DATE_RANGE"
    assert {item["stage_code"] for item in result["stage_window"]["candidate_windows"]} == {
        "MID_SEASON", "LATE_SEASON"
    }


def test_crop_without_planting_date_does_not_invent_stage_window():
    result = resolve_crop_phenology(
        "MAIZE_GRAIN",
        None,
        date(2026, 12, 17),
    )

    assert result["stage_window"]["status"] == "UNRESOLVED"
    assert result["stage_window"]["start_date"] is None


def test_stage_window_preserves_end_date_range_when_duration_varies_but_stage_is_resolved():
    result = resolve_crop_phenology(
        "POTATO",
        "2026-11-01",
        date(2027, 1, 15),
    )

    window = result["stage_window"]
    assert result["status"] == "STAGE_RESOLVED"
    assert result["resolved_stage_code"] == "MID_SEASON"
    assert window["status"] == "END_DATE_RANGE"
    assert window["start_date"] == "2026-12-26"
    assert window["end_date_range"] == {
        "minimum": "2027-01-24",
        "maximum": "2027-02-08",
    }


def test_phenology_exposes_previous_mid_and_current_late_stage_windows():
    result = resolve_crop_phenology(
        "TOMATO",
        "2026-01-01",
        date(2026, 4, 30),
    )

    assert result["resolved_stage_code"] == "LATE_SEASON"
    assert result["stage_windows_by_code"]["MID_SEASON"]["status"] == "RESOLVED"
    assert result["stage_windows_by_code"]["MID_SEASON"]["start_date"] == "2026-03-12"
    assert result["stage_windows_by_code"]["MID_SEASON"]["end_date_range"]["maximum"] == "2026-04-20"
    assert result["stage_windows_by_code"]["LATE_SEASON"]["status"] == "RESOLVED"
    assert result["stage_windows_by_code"]["LATE_SEASON"]["start_date"] == "2026-04-21"

def test_late_season_resolution_exposes_progress_fraction_for_daily_kc_interpolation():
    result = resolve_crop_phenology(
        "TOMATO",
        "2026-10-01",
        date(2027, 3, 1),
    )

    assert result["status"] == "STAGE_RESOLVED"
    assert result["resolved_stage_code"] == "LATE_SEASON"
    assert result["stage_progress_fraction_range"]["min"] == pytest.approx(1 / 30, abs=1e-6)
    assert result["stage_progress_fraction_range"]["max"] == pytest.approx(1 / 30, abs=1e-6)
