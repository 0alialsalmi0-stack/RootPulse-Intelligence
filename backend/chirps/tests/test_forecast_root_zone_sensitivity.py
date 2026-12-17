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


def climate_adjusted_kc_context(
    *,
    crop_code="TOMATO",
    late_status="ADJUSTED",
):
    def stage_evidence(stage_code):
        return {
            "stage_code": stage_code,
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "MODEL_ESTIMATE",
            "stage_period": {
                "valid_day_count": 40,
                "expected_observed_day_count": 40,
                "coverage_fraction": 1.0,
            },
        }

    return {
        "crop_code": crop_code,
        "status": "FULLY_ADJUSTED" if late_status in {
            "ADJUSTED", "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
        } else "PARTIALLY_ADJUSTED",
        "catalog_id": "ROOTPULSE_FAO56_REV1_2025_REFERENCE",
        "reference_only": True,
        "operational_use_allowed": False,
        "mid_season_status": "ADJUSTED",
        "late_season_status": late_status,
        "mid_season_climate_evidence": stage_evidence("MID_SEASON"),
        "late_season_climate_evidence": (
            stage_evidence("LATE_SEASON") if late_status == "ADJUSTED" else None
        ),
        "adjustment": {
            "reference_edition": "FAO56_REVISED_2025",
            "equation_kc_mid": "FAO56_REV1_2025_EQ_6_16",
            "equation_kc_end": "FAO56_REV1_2025_EQ_6_19",
            "wind_conversion": "FAO56_REV1_2025_EQ_3_50_LOG_PROFILE_10M_TO_2M",
            "operational_use_allowed": False,
            "kc_mid_adjusted_range": {
                "min": 1.2, "max": 1.25, "units": "dimensionless"
            },
            "kc_end_adjusted_range": (
                {"min": 0.9, "max": 0.95, "units": "dimensionless"}
                if late_status in {"ADJUSTED", "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"}
                else None
            ),
        },
    }


def test_forecast_uses_adjusted_kcmid_only_during_resolved_mid_season():
    result = simulate_forecast_root_zone_sensitivity(
        crop_code="TOMATO",
        planting_date_iso="2026-10-01",
        assessment_date=date(2026, 12, 20),
        forecast_records=[{
            "date": "2026-12-21",
            "et0_fao_evapotranspiration": 5.0,
            "precipitation_sum": 0.0,
        }],
        taw_range_mm=taw_range(),
        initial_depletion_range_mm={
            "state_date": "2026-12-20",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["current-farm-water-state"],
        },
        climate_adjusted_crop_coefficients=climate_adjusted_kc_context(),
    )

    day = result["daily"][0]
    assert day["phenology_status"] == "STAGE_RESOLVED"
    assert day["kc_adjustment_status"] == "MID_SEASON_KCMID_CLIMATE_ADJUSTED"
    assert day["kc_reference_range"] == {"min": 1.1, "max": 1.15}
    assert day["kc_applied_range"] == {"min": 1.2, "max": 1.25}
    assert day["kc_source_id"] == "FAO56_REV1_2025_STAGE_CLIMATE_ADJUSTED_REFERENCE"
    assert result["climate_adjusted_kc_context_applied"] is True
    assert result["operational_recommendation_allowed"] is False


def test_forecast_uses_adjusted_kcend_only_during_resolved_late_season():
    result = simulate_forecast_root_zone_sensitivity(
        crop_code="TOMATO",
        planting_date_iso="2026-10-01",
        assessment_date=date(2027, 2, 28),
        forecast_records=[
            {
                "date": "2027-03-01",
                "et0_fao_evapotranspiration": 5.0,
                "precipitation_sum": 0.0,
            },
            {
                "date": "2027-03-02",
                "et0_fao_evapotranspiration": 5.0,
                "precipitation_sum": 0.0,
            },
        ],
        taw_range_mm=taw_range(),
        initial_depletion_range_mm={
            "state_date": "2027-02-28",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["current-farm-water-state"],
        },
        climate_adjusted_crop_coefficients=climate_adjusted_kc_context(),
    )

    day = result["daily"][0]
    assert day["phenology_status"] == "STAGE_RESOLVED"
    assert day["kc_adjustment_status"] == "LATE_SEASON_KC_TRAJECTORY_CLIMATE_ADJUSTED"
    assert day["kc_reference_range"]["min"] == pytest.approx(1.091667, abs=1e-5)
    assert day["kc_reference_range"]["max"] == pytest.approx(1.141667, abs=1e-5)
    assert day["kc_applied_range"]["min"] == pytest.approx(1.19, abs=1e-6)
    assert day["kc_applied_range"]["max"] == pytest.approx(1.24, abs=1e-6)
    assert day["stage_progress_fraction_range"]["min"] == pytest.approx(1 / 30, abs=1e-6)
    assert result["daily"][1]["stage_progress_fraction_range"]["min"] == pytest.approx(2 / 30, abs=1e-6)
    assert result["daily"][1]["kc_applied_range"]["min"] < day["kc_applied_range"]["min"]
    assert result["climate_adjusted_kc_context_applied"] is True


def test_incomplete_late_season_climate_keeps_reference_kcend_in_forecast():
    result = simulate_forecast_root_zone_sensitivity(
        crop_code="TOMATO",
        planting_date_iso="2026-10-01",
        assessment_date=date(2027, 2, 28),
        forecast_records=[{
            "date": "2027-03-01",
            "et0_fao_evapotranspiration": 5.0,
            "precipitation_sum": 0.0,
        }],
        taw_range_mm=taw_range(),
        initial_depletion_range_mm={
            "state_date": "2027-02-28",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["current-farm-water-state"],
        },
        climate_adjusted_crop_coefficients=climate_adjusted_kc_context(
            late_status="LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY"
        ),
    )

    day = result["daily"][0]
    assert day["kc_adjustment_status"] == "REFERENCE_ONLY_NOT_CLIMATE_ADJUSTED"
    assert day["kc_applied_range"] == day["kc_reference_range"]
    assert result["climate_adjusted_kc_context_applied"] is False


def test_climate_adjusted_kc_context_must_match_the_forecast_crop():
    with pytest.raises(ForecastWaterBalanceError, match="does not match this crop"):
        simulate_forecast_root_zone_sensitivity(
            crop_code="TOMATO",
            planting_date_iso="2026-10-01",
            assessment_date=date(2026, 12, 20),
            forecast_records=[{
                "date": "2026-12-21",
                "et0_fao_evapotranspiration": 5.0,
                "precipitation_sum": 0.0,
            }],
            taw_range_mm=taw_range(),
            climate_adjusted_crop_coefficients=climate_adjusted_kc_context(
                crop_code="MAIZE_GRAIN"
            ),
        )

def test_forecast_rejects_climate_adjusted_kc_with_incomplete_stage_coverage():
    context = climate_adjusted_kc_context()
    context["mid_season_climate_evidence"]["stage_period"]["valid_day_count"] = 39

    with pytest.raises(ForecastWaterBalanceError, match="coverage is incomplete"):
        simulate_forecast_root_zone_sensitivity(
            crop_code="TOMATO",
            planting_date_iso="2026-10-01",
            assessment_date=date(2026, 12, 20),
            forecast_records=[{
                "date": "2026-12-21",
                "et0_fao_evapotranspiration": 5.0,
                "precipitation_sum": 0.0,
            }],
            taw_range_mm=taw_range(),
            climate_adjusted_crop_coefficients=context,
        )


def test_forecast_rejects_climate_adjustment_with_unrecognized_fao_equation_version():
    context = climate_adjusted_kc_context()
    context["adjustment"]["equation_kc_mid"] = "FAO56_EQ_62"

    with pytest.raises(ForecastWaterBalanceError, match="FAO-56 Revised 2025"):
        simulate_forecast_root_zone_sensitivity(
            crop_code="TOMATO",
            planting_date_iso="2026-10-01",
            assessment_date=date(2026, 12, 20),
            forecast_records=[{
                "date": "2026-12-21",
                "et0_fao_evapotranspiration": 5.0,
                "precipitation_sum": 0.0,
            }],
            taw_range_mm=taw_range(),
            climate_adjusted_crop_coefficients=context,
        )

def test_late_season_interpolates_adjusted_kcmid_to_unchanged_kcend_when_end_adjustment_not_required():
    context = climate_adjusted_kc_context(crop_code="SORGHUM_GRAIN")
    context["status"] = "FULLY_ADJUSTED"
    context["late_season_status"] = "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
    context["late_season_climate_evidence"] = None
    context["adjustment"]["kc_mid_adjusted_range"] = {
        "min": 1.1, "max": 1.2, "units": "dimensionless"
    }
    context["adjustment"]["kc_end_adjusted_range"] = {
        "min": 0.45, "max": 0.45, "units": "dimensionless"
    }

    result = simulate_forecast_root_zone_sensitivity(
        crop_code="SORGHUM_GRAIN",
        planting_date_iso="2026-03-01",
        assessment_date=date(2026, 6, 20),
        forecast_records=[{
            "date": "2026-06-21",
            "et0_fao_evapotranspiration": 5.0,
            "precipitation_sum": 0.0,
        }],
        taw_range_mm=taw_range(),
        initial_depletion_range_mm={
            "state_date": "2026-06-20",
            "min": 20.0,
            "max": 20.0,
            "source_ids": ["current-farm-water-state"],
        },
        climate_adjusted_crop_coefficients=context,
    )

    day = result["daily"][0]
    assert day["resolved_stage_code"] == "LATE_SEASON"
    assert day["kc_adjustment_status"] == (
        "LATE_SEASON_KCMID_ADJUSTED_KCEND_UNCHANGED_NO_ADJUSTMENT_REQUIRED"
    )
    assert day["stage_progress_fraction_range"]["min"] == pytest.approx(0.4)
    assert day["kc_applied_range"]["min"] == pytest.approx(0.84)
    assert day["kc_applied_range"]["max"] == pytest.approx(0.9)
