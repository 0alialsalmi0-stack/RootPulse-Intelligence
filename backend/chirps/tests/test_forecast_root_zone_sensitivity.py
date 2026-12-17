from datetime import date, timedelta

import pytest

from forecast_root_zone_sensitivity import (
    ForecastWaterBalanceError,
    simulate_forecast_root_zone_sensitivity,
)


def taw_range(minimum=100.0, maximum=100.0):
    return {
        "min": minimum,
        "max": maximum,
        "source_ids": ["soilgrids_crop_soil_capacity_reference"],
    }


def forecast_records(days=2, rain=0.0):
    return [
        {
            "date": (date(2026, 11, 20) + timedelta(days=index + 1)).isoformat(),
            "et0_fao_evapotranspiration": 5.0,
            "precipitation_sum": rain,
        }
        for index in range(days)
    ]


def run(initial=None, records=None, taw=None, max_scenarios=262144):
    return simulate_forecast_root_zone_sensitivity(
        crop_code="TOMATO",
        planting_date_iso="2026-10-01",
        assessment_date=date(2026, 11, 20),
        forecast_records=records or forecast_records(),
        taw_range_mm=taw or taw_range(),
        initial_depletion_range_mm=initial,
        max_scenarios=max_scenarios,
    )


def test_multi_day_forecast_uses_saved_state_and_returns_non_operational_envelope():
    result = run({
        "state_date": "2026-11-20",
        "min": 20.0,
        "max": 20.0,
        "source_ids": ["plot_water_balance_state_2026_11_20"],
    })

    assert result["status"] == "SENSITIVITY_ONLY"
    assert result["initial_state_range_supplied"] is True
    assert result["scenario_count"] == 4
    assert result["range_semantics"] == (
        "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY_NOT_PROVEN_BOUNDS"
    )
    assert result["corner_scenario_grid"]["interior_parameter_values_evaluated"] is False
    assert result["corner_scenario_grid"]["continuous_parameter_space_extrema_guaranteed"] is False
    assert len(result["daily"]) == 2
    assert result["daily"][0]["date"] == "2026-11-21"
    assert result["daily"][0]["range_semantics"] == (
        "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY"
    )
    assert result["daily"][0]["phenology_status"] == "STAGE_RESOLVED"
    assert result["daily"][0]["kc_reference_range"]["min"] < (
        result["daily"][0]["kc_reference_range"]["max"]
    )
    assert result["daily"][0]["status"] == "RAW_DEPLETION_THRESHOLD_NOT_CROSSED_ACROSS_GRID"
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_instruction"] is None


def test_depletion_near_raw_can_trigger_across_all_scenarios_without_releasing_advice():
    result = run({
        "state_date": "2026-11-20",
        "min": 48.0,
        "max": 48.0,
        "source_ids": ["plot_water_balance_state_2026_11_20"],
    })

    assert result["daily"][0]["status"] == "RAW_DEPLETION_THRESHOLD_CROSSED_ACROSS_GRID"
    assert result["daily"][0]["triggered_scenario_count"] == result["daily"][0]["scenario_count"]
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_instruction"] is None


def test_unknown_initial_depletion_spans_full_taw_and_keeps_result_uncertain():
    result = run()

    assert result["status"] == "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    assert result["initial_state_range_supplied"] is False
    assert result["initial_depletion_range_mm"] == {"min": 0.0, "max": 100.0}
    assert result["daily"][0]["status"] == "UNCERTAIN_OR_INCOMPLETE_RANGE"
    assert result["daily"][0]["triggered_scenario_count"] > 0
    assert result["daily"][0]["triggered_scenario_count"] < result["daily"][0]["scenario_count"]


def test_raw_precipitation_is_only_used_as_zero_to_raw_effective_rainfall_bound():
    result = run(
        {
            "state_date": "2026-11-20",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["plot_water_balance_state_2026_11_20"],
        },
        records=forecast_records(rain=8.0),
    )

    assert result["effective_rainfall_bound_method"] == (
        "BOUNDED_INTERVAL_NOT_EFFECTIVE_RAINFALL_POINT_ESTIMATE"
    )
    assert result["daily"][0]["effective_rainfall_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 8.0,
    }


def test_forecast_dates_must_be_consecutive_and_start_after_assessment_date():
    records = forecast_records()
    records[1]["date"] = "2026-11-24"
    with pytest.raises(ForecastWaterBalanceError, match="consecutive"):
        run(records=records)


def test_missing_raw_rainfall_or_et0_is_not_silently_replaced_with_zero():
    records = forecast_records()
    records[0]["precipitation_sum"] = None
    with pytest.raises(ForecastWaterBalanceError, match="precipitation_sum"):
        run(records=records)

    records = forecast_records()
    records[0]["et0_fao_evapotranspiration"] = None
    with pytest.raises(ForecastWaterBalanceError, match="et0_fao"):
        run(records=records)


def test_initial_state_must_be_current_for_assessment_date():
    with pytest.raises(ForecastWaterBalanceError, match="replay is required"):
        run({
            "state_date": "2026-11-19",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["stale_state"],
        })


def test_invalid_depletion_and_taw_ranges_are_rejected():
    with pytest.raises(ForecastWaterBalanceError, match="not exceed"):
        run({
            "state_date": "2026-11-20",
            "min": 0.0,
            "max": 110.0,
            "source_ids": ["invalid_state"],
        })

    with pytest.raises(ForecastWaterBalanceError, match="source_ids"):
        run(taw={
            "min": 100.0,
            "max": 100.0,
            "source_ids": [],
        })


def test_perennial_crop_uses_wide_management_kc_envelope_without_annual_stage_claim():
    result = simulate_forecast_root_zone_sensitivity(
        crop_code="DATE_PALM",
        planting_date_iso="2026-01-01",
        assessment_date=date(2026, 11, 20),
        forecast_records=forecast_records(),
        taw_range_mm=taw_range(),
    )

    assert result["daily"][0]["phenology_status"] == (
        "STAGE_DURATION_REFERENCE_UNAVAILABLE"
    )
    assert result["daily"][0]["possible_stages"] == []
    assert result["daily"][0]["kc_reference_range"]["min"] == pytest.approx(0.45)
    assert result["daily"][0]["kc_reference_range"]["max"] == pytest.approx(0.95)
    assert result["operational_recommendation_allowed"] is False


def test_scenario_count_is_bounded():
    with pytest.raises(ForecastWaterBalanceError, match="scenario"):
        run(
            initial={
                "state_date": "2026-11-20",
                "min": 0.0,
                "max": 100.0,
                "source_ids": ["full_range_state"],
            },
            records=forecast_records(days=7, rain=10.0),
            max_scenarios=10,
        )

def test_operation_aware_daily_bounds_are_propagated_without_assuming_gross_equals_net():
    records = forecast_records()
    records[0]["net_irrigation_bound_mm"] = {
        "min": 0.0,
        "max": 20.0,
        "source_ids": ["irrigation-operation-logged-depth"],
    }
    result = run(
        {
            "state_date": "2026-11-20",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["plot_water_balance_state_2026_11_20"],
        },
        records=records,
    )

    day = result["daily"][0]
    assert day["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 20.0,
    }
    assert day["net_irrigation_source_ids"] == [
        "irrigation-operation-logged-depth"
    ]
    assert day["depletion_range_mm"]["minimum"] < day["depletion_range_mm"]["maximum"]
    assert result["operational_recommendation_allowed"] is False


def test_separately_sourced_observed_rainfall_bound_can_replace_missing_raw_forecast_rain():
    records = forecast_records()
    records[0]["precipitation_sum"] = None
    records[0]["effective_rainfall_bound_mm"] = {
        "min": 0.0,
        "max": 6.0,
        "source_ids": ["farm-observed-rainfall-log-001"],
    }
    result = run(
        {
            "state_date": "2026-11-20",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["plot_water_balance_state_2026_11_20"],
        },
        records=records,
    )

    assert result["daily"][0]["effective_rainfall_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 6.0,
    }
    assert result["daily"][0]["effective_rainfall_source_ids"] == [
        "farm-observed-rainfall-log-001"
    ]


def test_daily_irrigation_and_rainfall_bounds_require_provenance_and_physical_order():
    records = forecast_records()
    records[0]["net_irrigation_bound_mm"] = {
        "min": 0.0,
        "max": 10.0,
        "source_ids": [],
    }
    with pytest.raises(ForecastWaterBalanceError, match="source_ids"):
        run(records=records)

    records = forecast_records(rain=4.0)
    records[0]["effective_rainfall_bound_mm"] = {
        "min": 0.0,
        "max": 5.0,
        "source_ids": ["rain-source"],
    }
    with pytest.raises(ForecastWaterBalanceError, match="cannot exceed raw"):
        run(records=records)
