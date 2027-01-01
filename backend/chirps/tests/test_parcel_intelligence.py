from datetime import date, datetime, timedelta, timezone

import pytest

from parcel_intelligence import (
    ParcelIntelligenceError,
    build_parcel_intelligence,
)


FARM = {
    "farm_id": "farm-1",
    "latitude": 15.5,
    "longitude": 48.2,
    "timezone": "Asia/Aden",
}
PLOT = {
    "plot_id": "plot-1",
    "crop_code": "TOMATO",
    "planting_date": date(2026, 10, 1),
}


def snapshot(day_offset, *, ndvi=None, ndmi=None, item_id=None,
             pixel_count=50, pixel_fraction=0.8, source_status="USABLE_SURFACE_INDICATORS"):
    acquired = datetime(2026, 10, 1, tzinfo=timezone.utc) + timedelta(days=day_offset)
    sources = {}
    if ndvi is not None or ndmi is not None:
        sources["sentinel2"] = {
            "status": source_status,
            "processed_scene": {
                "status": "USABLE_SURFACE_INDICATORS",
                "item_id": item_id or f"scene-{day_offset}",
                "acquired_at": acquired.isoformat().replace("+00:00", "Z"),
                "valid_pixel_count": pixel_count,
                "valid_pixel_fraction": pixel_fraction,
                "ndvi_median": ndvi,
                "ndmi_median": ndmi,
            },
        }
    return {
        "farm_id": "farm-1",
        "plot_id": "plot-1",
        "snapshot_id": f"snapshot-{day_offset}-{item_id or 'a'}",
        "assessment_date": acquired.date(),
        "status": "COMPLETE",
        "started_at": acquired + timedelta(hours=1),
        "completed_at": acquired + timedelta(hours=1, minutes=1),
        "result": {
            "farm_id": "farm-1",
            "plot_id": "plot-1",
            "assessment_date": acquired.date().isoformat(),
            "sources": sources,
        },
    }


def build(rows, *, plot=None, assessments=None):
    return build_parcel_intelligence(
        farm=FARM,
        plot=plot or PLOT,
        snapshots=rows,
        assessments=assessments or [],
        as_of_date=date(2026, 12, 27),
    )


def test_three_distinct_scenes_produce_descriptive_surface_index_trends_only():
    rows = [
        snapshot(0, ndvi=0.30, ndmi=0.08),
        snapshot(30, ndvi=0.42, ndmi=0.11),
        snapshot(60, ndvi=0.51, ndmi=0.14),
    ]

    result = build(rows)

    assert result["status"] == "TEMPORAL_INDICATORS_AVAILABLE"
    assert result["vegetation_change_screen"]["ndvi"]["status"] == (
        "DESCRIPTIVE_TREND_AVAILABLE"
    )
    assert result["vegetation_change_screen"]["ndvi"]["direction"] == "INCREASING"
    assert result["vegetation_change_screen"]["ndmi"]["direction"] == "INCREASING"
    assert len(result["time_series"]["sentinel2_surface_indicators"]["observations"]) == 3
    assert result["time_series"]["sentinel2_surface_indicators"]["missing_months_interpolated"] is False
    assert result["vegetation_change_screen"]["diagnosis"] is False
    assert result["vegetation_change_screen"]["root_zone_moisture_inferred_from_indices"] is False
    assert result["policy"]["operational_recommendation_allowed"] is False
    assert result["policy"]["irrigation_instruction"] is None


def test_legacy_persisted_assessments_feed_temporal_series_without_new_snapshots():
    assessments = []
    for offset, ndvi, ndmi in (
        (0, 0.30, 0.09),
        (30, 0.41, 0.12),
        (60, 0.52, 0.16),
    ):
        evidence_snapshot = snapshot(offset, ndvi=ndvi, ndmi=ndmi)
        assessments.append({
            "assessment_id": f"assessment-{offset}",
            "farm_id": "farm-1",
            "plot_id": "plot-1",
            "assessment_date": evidence_snapshot["assessment_date"],
            "status": "COMPLETE",
            "created_at": evidence_snapshot["completed_at"],
            "result": {
                "assessment_status": "COMPLETED",
                "collection": evidence_snapshot["result"],
            },
        })

    result = build([], assessments=assessments)

    assert result["status"] == "TEMPORAL_INDICATORS_AVAILABLE"
    assert result["data_quality"]["persisted_snapshot_count"] == 0
    assert result["data_quality"]["legacy_assessment_evidence_record_count"] == 3
    assert result["data_quality"]["usable_snapshot_count"] == 3
    assert result["vegetation_change_screen"]["ndvi"]["direction"] == "INCREASING"
    assert result["policy"]["operational_recommendation_allowed"] is False


def test_historical_vegetation_deviation_requires_six_dates_and_is_not_a_health_class():
    rows = [
        snapshot(-30, ndvi=0.20, ndmi=0.08),
        snapshot(-12, ndvi=0.30, ndmi=0.12),
        snapshot(6, ndvi=0.25, ndmi=0.10),
        snapshot(24, ndvi=0.28, ndmi=0.11),
        snapshot(42, ndvi=0.24, ndmi=0.09),
        snapshot(60, ndvi=0.60, ndmi=0.25),
    ]

    result = build(rows)
    ndvi = result["vegetation_change_screen"]["ndvi_historical_deviation"]

    assert ndvi["status"] == "DESCRIPTIVE_HISTORICAL_DEVIATION_AVAILABLE"
    assert ndvi["observation_count"] == 6
    assert ndvi["baseline_observation_count"] == 5
    assert ndvi["prior_median"] == pytest.approx(0.25)
    assert ndvi["absolute_departure"] == pytest.approx(0.35)
    assert ndvi["robust_mad_units"] is not None
    assert ndvi["probability"] is None
    assert ndvi["health_class"] is None
    assert ndvi["diagnosis"] is False
    assert result["policy"]["operational_recommendation_allowed"] is False


def test_historical_vegetation_deviation_stays_unassessed_with_short_history():
    result = build([
        snapshot(0, ndvi=0.20, ndmi=0.08),
        snapshot(30, ndvi=0.30, ndmi=0.12),
        snapshot(60, ndvi=0.25, ndmi=0.10),
    ])

    deviation = result["vegetation_change_screen"]["ndvi_historical_deviation"]
    assert deviation["status"] == "INSUFFICIENT_HISTORICAL_BASELINE"
    assert deviation["absolute_departure"] is not None
    assert deviation["robust_mad_units"] is None
    assert deviation["probability"] is None
    assert deviation["health_class"] is None


def test_two_scenes_do_not_get_promoted_to_a_trend():
    result = build([
        snapshot(0, ndvi=0.3, ndmi=0.1),
        snapshot(60, ndvi=0.5, ndmi=0.2),
    ])

    trend = result["vegetation_change_screen"]["ndvi"]
    assert trend["status"] == "INSUFFICIENT_OBSERVATIONS"
    assert trend["slope_per_day"] is None
    assert trend["direction"] is None


def test_multiple_scenes_on_same_date_do_not_get_extra_trend_weight():
    rows = [
        snapshot(0, ndvi=0.30, ndmi=0.10, item_id="day-0-low", pixel_count=30, pixel_fraction=0.40),
        snapshot(0, ndvi=0.35, ndmi=0.12, item_id="day-0-best", pixel_count=80, pixel_fraction=0.90),
        snapshot(30, ndvi=0.42, ndmi=0.14, item_id="day-30"),
        snapshot(60, ndvi=0.50, ndmi=0.18, item_id="day-60"),
    ]

    result = build(rows)
    series = result["time_series"]["sentinel2_surface_indicators"]["observations"]
    trend = result["vegetation_change_screen"]["ndvi"]

    assert len(series) == 4
    assert trend["observation_count"] == 3
    assert trend["first_value"] == pytest.approx(0.35)
    assert trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"


def test_duplicate_scenes_from_repeated_snapshots_are_not_counted_twice():
    rows = [
        snapshot(0, ndvi=0.3, ndmi=0.1, item_id="same-scene"),
        snapshot(0, ndvi=0.3, ndmi=0.1, item_id="same-scene"),
        snapshot(60, ndvi=0.5, ndmi=0.2, item_id="later-scene"),
    ]

    result = build(rows)
    trend = result["vegetation_change_screen"]["ndvi"]

    assert len(result["time_series"]["sentinel2_surface_indicators"]["observations"]) == 2
    assert trend["status"] == "INSUFFICIENT_OBSERVATIONS"


def test_scene_with_insufficient_pixels_is_not_used():
    result = build([
        snapshot(0, ndvi=0.3, ndmi=0.1, pixel_count=10),
        snapshot(30, ndvi=0.4, ndmi=0.2),
        snapshot(60, ndvi=0.5, ndmi=0.3),
    ])

    observations = result["time_series"]["sentinel2_surface_indicators"]["observations"]
    assert len(observations) == 2
    assert result["vegetation_change_screen"]["ndvi"]["status"] == (
        "INSUFFICIENT_OBSERVATIONS"
    )


def test_wapor_rsm_is_kept_separate_and_never_labelled_volumetric_root_moisture():
    rows = []
    for offset, value in ((0, 0.35), (10, 0.42)):
        row = snapshot(offset)
        row["result"]["sources"]["wapor"] = {
            "status": "AVAILABLE",
            "polygon_summary": {
                "mapset_code": "L1-RSM-D",
                "variable": "RSM",
                "temporal_support": {"end_date": (date(2026, 10, 1) + timedelta(days=offset)).isoformat()},
                "unit": "fraction",
                "scale_factor": 0.001,
                "statistics": {"mean": value},
                "valid_pixel_count": 8,
                "valid_pixel_fraction": 0.75,
                "geometry_coverage_fraction": 1.0,
                "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
                "not_direct_root_zone_measurement": True,
                "source_id": "fao_wapor_v3_l1",
            },
        }
        rows.append(row)

    result = build(rows)
    wapor = result["time_series"]["wapor_relative_soil_moisture_index"]

    assert len(wapor["observations"]) == 2
    assert wapor["observations"][0]["value_percent"] == pytest.approx(35.0)
    assert wapor["not_volumetric_soil_moisture"] is True
    assert wapor["not_direct_root_zone_measurement"] is True
    assert "wapor_relative_soil_moisture_index" in result["time_series"]
    assert "root_zone_context" in result


def test_wapor_rsm_time_series_can_show_a_relative_trend_without_becoming_root_moisture():
    rows = []
    for offset, value in ((0, 0.30), (30, 0.40), (60, 0.55)):
        row = snapshot(offset)
        row["result"]["sources"]["wapor"] = {
            "status": "AVAILABLE",
            "polygon_summary": {
                "mapset_code": "L1-RSM-D",
                "variable": "RSM",
                "temporal_support": {
                    "end_date": (date(2026, 10, 1) + timedelta(days=offset)).isoformat()
                },
                "unit": "fraction",
                "scale_factor": 0.001,
                "statistics": {"mean": value},
                "valid_pixel_count": 8,
                "valid_pixel_fraction": 0.75,
                "geometry_coverage_fraction": 1.0,
                "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
                "not_direct_root_zone_measurement": True,
                "source_id": "fao_wapor_v3_l1",
            },
        }
        rows.append(row)

    result = build(rows)
    wapor = result["time_series"]["wapor_relative_soil_moisture_index"]
    l1_trend = wapor["descriptive_trends_by_mapset"]["L1-RSM-D"]

    assert result["status"] == "TEMPORAL_INDICATORS_AVAILABLE"
    assert l1_trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
    assert l1_trend["direction"] == "INCREASING"
    assert wapor["not_volumetric_soil_moisture"] is True
    assert wapor["not_direct_root_zone_measurement"] is True
    assert result["vegetation_change_screen"]["status"] == (
        "INSUFFICIENT_SURFACE_TEMPORAL_EVIDENCE"
    )
    assert result["policy"]["operational_recommendation_allowed"] is False


def test_wapor_l1_and_l2_trends_are_never_combined_across_resolutions():
    rows = []
    for offset, mapset, value in (
        (0, "L1-RSM-D", 0.30),
        (30, "L1-RSM-D", 0.40),
        (60, "L1-RSM-D", 0.55),
        (0, "L2-RSM-D", 0.70),
        (30, "L2-RSM-D", 0.60),
        (60, "L2-RSM-D", 0.45),
    ):
        row = snapshot(offset)
        row["snapshot_id"] = f"{mapset}-{offset}"
        row["result"]["sources"]["wapor"] = {
            "status": "AVAILABLE",
            "polygon_summary": {
                "mapset_code": mapset,
                "variable": "RSM",
                "temporal_support": {
                    "end_date": (date(2026, 10, 1) + timedelta(days=offset)).isoformat()
                },
                "unit": "fraction",
                "scale_factor": 0.001,
                "statistics": {"mean": value},
                "valid_pixel_count": 8,
                "valid_pixel_fraction": 0.75,
                "geometry_coverage_fraction": 1.0,
                "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
                "not_direct_root_zone_measurement": True,
                "source_id": (
                    "fao_wapor_v3_l1" if mapset.startswith("L1-")
                    else "fao_wapor_v3_l2"
                ),
            },
        }
        rows.append(row)

    result = build(rows)
    trends = result["time_series"]["wapor_relative_soil_moisture_index"][
        "descriptive_trends_by_mapset"
    ]

    assert trends["L1-RSM-D"]["direction"] == "INCREASING"
    assert trends["L2-RSM-D"]["direction"] == "DECREASING"
    assert trends["L1-RSM-D"]["observation_count"] == 3
    assert trends["L2-RSM-D"]["observation_count"] == 3


def test_reanalysis_time_series_can_be_available_without_claiming_vegetation_change():
    row = snapshot(60)
    records = []
    for offset, value in ((0, 4.0), (30, 4.5), (60, 5.0)):
        records.append({
            "date": (date(2026, 10, 1) + timedelta(days=offset)).isoformat(),
            "et0_fao_evapotranspiration": value,
            "precipitation_sum": 0.0,
        })
    row["result"]["sources"]["historical_weather"] = {
        "status": "AVAILABLE",
        "evidence": {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "records": records,
        },
    }

    result = build([row])

    assert result["status"] == "TEMPORAL_INDICATORS_AVAILABLE"
    assert result["vegetation_change_screen"]["status"] == (
        "INSUFFICIENT_SURFACE_TEMPORAL_EVIDENCE"
    )
    trend = result["time_series"]["open_meteo_era5_reanalysis"]["et0_reference_trend"]
    assert trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
    assert trend["direction"] == "INCREASING"
    assert result["time_series"]["open_meteo_era5_reanalysis"][
        "raw_precipitation_is_effective_rainfall"
    ] is False


def test_future_sentinel_scenes_and_unknown_wapor_units_are_excluded():
    future = snapshot(120, ndvi=0.8, ndmi=0.5)
    future_wapor = {
        "status": "AVAILABLE",
        "polygon_summary": {
            "mapset_code": "L1-RSM-D",
            "variable": "RSM",
            "temporal_support": {"end_date": "2027-01-29"},
            "unit": "mm",
            "scale_factor": 0.001,
            "statistics": {"mean": 0.45},
            "valid_pixel_count": 8,
            "valid_pixel_fraction": 0.8,
            "geometry_coverage_fraction": 1.0,
            "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
            "not_direct_root_zone_measurement": True,
            "source_id": "fao_wapor_v3_l1",
        },
    }
    future["result"]["sources"]["wapor"] = future_wapor

    result = build([future])

    assert result["time_series"]["sentinel2_surface_indicators"]["observations"] == []
    assert result["time_series"]["wapor_relative_soil_moisture_index"]["observations"] == []
    assert result["status"] == "INSUFFICIENT_TEMPORAL_EVIDENCE"


def test_forecast_and_reanalysis_weather_remain_distinct_and_rain_is_raw():
    row = snapshot(60, ndvi=0.4, ndmi=0.2)
    row["result"]["sources"]["weather"] = {
        "status": "AVAILABLE",
        "evidence": {
            "source_id": "open_meteo_forecast",
            "records": [
                {"date": "2026-11-30", "et0_fao_evapotranspiration": 5.2, "precipitation_sum": 3.0}
            ],
        },
    }
    row["result"]["sources"]["historical_weather"] = {
        "status": "AVAILABLE",
        "evidence": {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "records": [
                {"date": "2026-11-29", "et0_fao_evapotranspiration": 4.7, "precipitation_sum": 2.0}
            ],
        },
    }

    result = build([row])
    forecast = result["time_series"]["open_meteo_forecast"]
    historical = result["time_series"]["open_meteo_era5_reanalysis"]

    assert forecast["et0_reference"][0]["value"] == pytest.approx(5.2)
    assert historical["et0_reference"][0]["value"] == pytest.approx(4.7)
    assert forecast["et0_reference"][0]["source_id"] != historical["et0_reference"][0]["source_id"]
    assert forecast["raw_precipitation_is_effective_rainfall"] is False
    assert historical["raw_precipitation_is_effective_rainfall"] is False
    assert historical["separate_product_from_forecast"] is True
    assert historical["independent_validation"] is False


def test_crop_selection_is_not_represented_as_machine_inference():
    result = build([], plot={"plot_id": "plot-1", "crop_code": "TOMATO", "planting_date": None})

    assert result["crop_context"]["status"] == "FARMER_REPORTED_OR_SELECTED"
    assert result["crop_context"]["crop_inference"]["status"] == "NOT_ASSESSED"
    assert result["crop_context"]["crop_inference"]["probability"] is None
    assert result["crop_context"]["phenology_reference"]["status"] == "PLANTING_DATE_MISSING"
    assert result["crop_context"]["phenology_reference"]["is_observed_stage"] is False


def test_phenology_from_planting_date_is_explicitly_a_reference_not_an_observation():
    result = build(
        [],
        plot={
            "plot_id": "plot-1",
            "crop_code": "TOMATO",
            "planting_date": date(2026, 10, 1),
        },
    )
    phenology = result["crop_context"]["phenology_reference"]

    assert phenology["status"] == "STAGE_RESOLVED"
    assert phenology["evidence_class"] == "HISTORICAL_REFERENCE"
    assert phenology["is_observed_stage"] is False
    assert phenology["operational_use_allowed"] is False


def test_root_zone_sensitivity_is_never_reported_as_probability():
    assessment = {
        "farm_id": "farm-1",
        "plot_id": "plot-1",
        "assessment_date": date(2026, 12, 1),
        "status": "PARTIAL",
        "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "result": {
            "assessment": {
                "evidence": {
                    "root_zone_water_balance": {
                        "available": False,
                        "status": "UNAVAILABLE",
                        "reason": "WATER_BALANCE_NOT_CONTINUOUS",
                    }
                }
            },
            "forecast_water_balance": {
                "status": "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED",
                "scenario_count": 4,
                "range_semantics": "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY_NOT_PROVEN_BOUNDS",
                "initial_state_range_supplied": False,
            },
            "historical_root_zone_spinup": {"status": "DEFERRED"},
        },
    }

    result = build([], assessments=[assessment])
    water = result["root_zone_context"]

    assert water["water_balance"]["available"] is False
    assert water["forecast_sensitivity"]["status"] == (
        "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    )
    assert water["forecast_sensitivity"]["sensitivity_is_probability"] is False
    assert water["operational_recommendation_allowed"] is False


def test_wrong_farm_or_plot_assessment_is_rejected():
    assessment = {
        "farm_id": "another-farm",
        "plot_id": "plot-1",
        "assessment_date": date(2026, 12, 1),
        "status": "COMPLETE",
        "result": {"collection": {"sources": {}}},
    }

    with pytest.raises(ParcelIntelligenceError, match="different farm or plot"):
        build([], assessments=[assessment])


def test_wrong_farm_or_plot_snapshot_is_rejected():
    row = snapshot(0, ndvi=0.3, ndmi=0.1)
    row["plot_id"] = "another-plot"

    with pytest.raises(ParcelIntelligenceError, match="different farm or plot"):
        build([row])


def test_non_finite_or_out_of_range_index_is_ignored_not_clamped():
    row = snapshot(0, ndvi=5.0, ndmi=float("nan"))
    result = build([row])

    assert result["time_series"]["sentinel2_surface_indicators"]["observations"] == []
    assert result["vegetation_change_screen"]["ndvi"]["status"] == "NOT_ASSESSED"


def test_incomplete_history_is_reported_without_claiming_a_missing_value_is_zero():
    row = snapshot(0, ndvi=0.3, ndmi=0.1)
    row["status"] = "FAILED"

    result = build([row])

    assert result["status"] == "NO_COMPLETED_EVIDENCE_HISTORY"
    assert result["data_quality"]["usable_snapshot_count"] == 0
    assert result["data_quality"]["no_data_converted_to_zero"] is False


def test_root_zone_context_exposes_historical_replay_and_forecast_ranges_without_current_or_probability_claims():
    assessment = {
        "farm_id": "farm-1",
        "plot_id": "plot-1",
        "assessment_date": date(2026, 12, 27),
        "status": "COMPLETE",
        "created_at": datetime(2026, 12, 27, tzinfo=timezone.utc),
        "result": {
            "assessment": {
                "evidence": {
                    "root_zone_water_balance": {
                        "available": False,
                        "status": "REPLAY_REQUIRED",
                        "reason": "NO_CONTINUOUS_CURRENT_STATE",
                        "state_date": None,
                        "continuity_status": "DISCONTINUOUS",
                    }
                }
            },
            "forecast_water_balance": {
                "model_version": "ROOTPULSE_MULTI_DAY_ROOT_ZONE_ENVELOPE_1.2",
                "status": "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED",
                "forecast_source_id": "open_meteo_forecast",
                "scenario_count": 16,
                "valid_scenario_count": 14,
                "excluded_scenario_count": 2,
                "range_semantics": "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY_NOT_PROVEN_BOUNDS",
                "scenario_semantics": "LOW_HIGH_ENDPOINT_GRID_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
                "initial_state_range_supplied": False,
                "initial_depletion_range_mm": {"min": 0.0, "max": 80.0},
                "total_available_water_range_mm": {"min": 90.0, "max": 120.0},
                "daily": [
                    {
                        "date": "2026-12-28",
                        "status": "UNCERTAIN_OR_INCOMPLETE_RANGE",
                        "depletion_range_mm": {"minimum": 10.0, "maximum": 30.0},
                        "readily_available_water_range_mm": {"minimum": 30.0, "maximum": 50.0},
                        "potential_crop_et_range_mm": {"minimum": 4.0, "maximum": 6.0},
                        "effective_rainfall_bound_mm": {"minimum": 0.0, "maximum": 2.0},
                        "net_irrigation_bound_mm": {"minimum": 0.0, "maximum": 0.0},
                    }
                ],
            },
            "historical_root_zone_spinup": {
                "status": "HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT",
                "historical_source_id": "open_meteo_era5_seamless_reanalysis",
                "historical_end_date": "2026-12-22",
                "assessment_date": "2026-12-27",
                "uncovered_recent_dates": [
                    "2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"
                ],
                "current_state_available": False,
                "initial_state_known": False,
                "irrigation_log_completeness_verified": False,
                "replay": {
                    "method": "DAILY_FAO56_KS_CONSERVATIVE_INTERVAL_PROPAGATION",
                    "crop_code": "TOMATO",
                    "planting_date": "2026-10-01",
                    "state_date": "2026-12-22",
                    "day_count": 83,
                    "initial_depletion_range_mm": {"minimum": 0.0, "maximum": 50.0},
                    "current_depletion_range_mm": {"minimum": 25.0, "maximum": 70.0},
                    "current_total_available_water_range_mm": {
                        "minimum": 80.0, "maximum": 110.0, "source_ids": ["soilgrids"]
                    },
                    "interval_semantics": "CONSERVATIVE_INTERVAL_ENVELOPE_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
                    "source_ids_used": ["era5", "soilgrids", "crop-reference"],
                },
                "operational_recommendation_allowed": False,
                "irrigation_instruction": None,
            },
        },
    }

    result = build([], assessments=[assessment])
    water = result["root_zone_context"]

    assert water["water_balance"]["status"] == "REPLAY_REQUIRED"
    assert water["historical_spinup"]["status"] == "HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT"
    assert water["historical_spinup"]["evidence_class"] == "ESTIMATED"
    assert water["historical_spinup"]["historical_end_date"] == "2026-12-22"
    assert water["historical_spinup"]["uncovered_recent_day_count"] == 5
    assert water["historical_spinup"]["current_state_available"] is False
    assert water["historical_spinup"]["replay"]["terminal_depletion_range_mm"] == {
        "minimum": 25.0, "maximum": 70.0
    }
    assert water["historical_spinup"]["replay"]["terminal_total_available_water_range_mm"] == {
        "minimum": 80.0, "maximum": 110.0
    }
    assert water["forecast_sensitivity"]["scenario_count"] == 16
    assert water["forecast_sensitivity"]["evidence_class"] == "FORECAST"
    assert water["forecast_sensitivity"]["initial_state_range_supplied"] is False
    assert water["forecast_sensitivity"]["sensitivity_is_probability"] is False
    assert water["forecast_sensitivity"]["confidence_interval_claimed"] is False
    assert water["forecast_sensitivity"]["daily"][0]["depletion_range_mm"] == {
        "minimum": 10.0, "maximum": 30.0
    }
    assert water["soil_salinity"]["status"] == "NOT_ASSESSED"
    assert water["water_productivity"]["status"] == "NOT_ASSESSED"
    assert water["operational_recommendation_allowed"] is False


def test_root_zone_context_ignores_invalid_numeric_ranges_without_fabricating_values():
    assessment = {
        "farm_id": "farm-1",
        "plot_id": "plot-1",
        "assessment_date": date(2026, 12, 27),
        "status": "PARTIAL",
        "created_at": datetime(2026, 12, 27, tzinfo=timezone.utc),
        "result": {
            "forecast_water_balance": {
                "status": "SENSITIVITY_ONLY",
                "initial_depletion_range_mm": {"min": float("nan"), "max": 10.0},
                "total_available_water_range_mm": {"min": 20.0, "max": 10.0},
                "daily": [
                    {"date": "2026-12-28", "depletion_range_mm": {"minimum": -2, "maximum": 5}}
                ],
            },
            "historical_root_zone_spinup": {
                "status": "DEFERRED",
                "replay": {
                    "current_depletion_range_mm": {"minimum": 4.0, "maximum": float("inf")}
                },
            },
        },
    }

    result = build([], assessments=[assessment])
    water = result["root_zone_context"]

    assert water["forecast_sensitivity"]["initial_depletion_range_mm"] is None
    assert water["forecast_sensitivity"]["total_available_water_range_mm"] is None
    assert water["forecast_sensitivity"]["daily"][0]["depletion_range_mm"] is None
    assert water["historical_spinup"]["replay"]["terminal_depletion_range_mm"] is None
    assert water["operational_recommendation_allowed"] is False

def test_sentinel2_subregions_keep_independent_temporal_series_without_cross_block_averaging():
    rows = []
    for offset, values in (
        (0, {"R1C1": (0.20, 0.10), "R1C2": (0.70, 0.45), "R2C1": (0.30, 0.15), "R2C2": (0.60, 0.35)}),
        (30, {"R1C1": (0.30, 0.20), "R1C2": (0.60, 0.40), "R2C1": (0.35, 0.20), "R2C2": (0.55, 0.30)}),
        (60, {"R1C1": (0.40, 0.30), "R1C2": (0.50, 0.35), "R2C1": (0.40, 0.25), "R2C2": (0.50, 0.25)}),
    ):
        row = snapshot(offset, ndvi=0.45, ndmi=0.20, pixel_count=80, pixel_fraction=0.9)
        scene = row["result"]["sources"]["sentinel2"]["processed_scene"]
        scene["subregion_summaries"] = {
            "status": "SUBREGION_SCREENING_AVAILABLE",
            "layout": "EQUAL_PIXEL_GRID_2X2",
            "orientation": "PROJECTED_RASTER_ROW_COLUMN_NOT_COMPASS",
            "subregions": [
                {
                    "grid_cell_id": cell_id,
                    "status": "USABLE_SUBREGION_INDICATORS",
                    "valid_pixel_count": 20,
                    "minimum_valid_pixels": 4,
                    "valid_pixel_fraction": 0.8,
                    "ndvi_median": pair[0],
                    "ndmi_median": pair[1],
                }
                for cell_id, pair in values.items()
            ],
        }
        rows.append(row)

    result = build(rows)
    spatial = result["time_series"]["sentinel2_spatial_subregions"]

    assert spatial["status"] == "SUBREGION_TEMPORAL_ANALYSIS_AVAILABLE"
    assert spatial["layout"] == "EQUAL_PIXEL_GRID_2X2"
    assert spatial["usable_temporal_subregion_count"] == 4
    regions = {item["grid_cell_id"]: item for item in spatial["regions"]}
    assert regions["R1C1"]["ndvi_trend"]["direction"] == "INCREASING"
    assert regions["R1C2"]["ndvi_trend"]["direction"] == "DECREASING"
    assert regions["R1C1"]["ndmi_trend"]["direction"] == "INCREASING"
    assert regions["R1C2"]["ndmi_trend"]["direction"] == "DECREASING"
    assert all(item["ndvi_trend"]["observation_count"] == 3 for item in regions.values())
    assert all(item["status"] == "SUBREGION_TEMPORAL_TRENDS_AVAILABLE" for item in regions.values())
    assert spatial["missing_values_interpolated"] is False
    assert spatial["scenes_averaged_within_date"] is False
    assert spatial["evidence_class"] == "DERIVED_PRODUCT"
    assert spatial["crop_stress_diagnosis"] is False
    assert spatial["root_zone_moisture_inferred"] is False
    assert spatial["irrigation_recommendation_allowed"] is False


def test_legacy_scenes_without_subregion_summaries_remain_unassessed():
    rows = [
        snapshot(0, ndvi=0.2, ndmi=0.1),
        snapshot(30, ndvi=0.3, ndmi=0.2),
        snapshot(60, ndvi=0.4, ndmi=0.3),
    ]

    result = build(rows)
    spatial = result["time_series"]["sentinel2_spatial_subregions"]

    assert spatial["status"] == "NOT_ASSESSED"
    assert spatial["usable_temporal_subregion_count"] == 0
    assert all(item["status"] == "INSUFFICIENT_SUBREGION_HISTORY" for item in spatial["regions"])
    assert all(item["observations"] == [] for item in spatial["regions"])

def test_parcel_intelligence_builds_multi_source_irrigation_event_screen_from_persisted_history():
    from datetime import date, timedelta

    rows = []
    scene_days = [
        (date(2026, 10, 1), -15.0, -22.0, 0.20, "S1-A", "S2-A"),
        (date(2026, 10, 11), -13.5, -20.5, 0.31, "S1-B", "S2-B"),
    ]
    rainfall_records = []
    for offset in range(1, 11):
        day = date(2026, 10, 1) + timedelta(days=offset)
        rainfall_records.append({
            "date": day.isoformat(),
            "precipitation_sum": 0.0,
            "et0_fao_evapotranspiration": 5.0,
        })
    for day, vv, vh, ndmi, radar_id, optical_id in scene_days:
        row = snapshot((day - date(2026, 10, 1)).days, ndvi=0.45, ndmi=ndmi,
                       item_id=optical_id, pixel_count=80, pixel_fraction=0.9)
        sources = row["result"]["sources"]
        sources["sentinel2"]["processed_scene"]["acquired_at"] = (
            day.isoformat() + "T07:00:00Z"
        )
        sources["sentinel1"] = {
            "status": "USABLE_TERRAIN_CORRECTED_BACKSCATTER",
            "scene_metadata": {
                "item_id": radar_id,
                "acquired_at": day.isoformat() + "T06:00:00Z",
            },
            "processed_scene": {
                "status": "USABLE_TERRAIN_CORRECTED_BACKSCATTER",
                "valid_pixel_count": 80,
                "valid_pixel_fraction": 0.9,
                "gamma0_vv_db_median": vv,
                "gamma0_vh_db_median": vh,
            },
        }
        sources["historical_weather"] = {
            "status": "AVAILABLE",
            "evidence": {
                "source_id": "open_meteo_era5_seamless_reanalysis",
                "records": rainfall_records,
            },
        }
        rows.append(row)

    result = build(rows, as_of_date=date(2026, 10, 20))
    engine = result["irrigation_event_intelligence"]

    assert engine["engine_id"] == "IRRIGATION_EVENT_INTELLIGENCE"
    assert engine["status"] == "POTENTIAL_RESPONSE_SCREEN_AVAILABLE"
    assert engine["recorded_irrigation_operations"] == []
    assert len(engine["event_windows"]) == 1
    window = engine["event_windows"][0]
    assert window["status"] == "POTENTIAL_IRRIGATION_RESPONSE_SCREEN"
    assert window["confirmed_irrigation_event"] is False
    assert window["probability"] is None
    assert window["rainfall_context"]["coverage_complete"] is True
    assert result["time_series"]["sentinel1_terrain_corrected_backscatter"]["observations"][0]["gamma0_vv_db_median"] == -15.0

