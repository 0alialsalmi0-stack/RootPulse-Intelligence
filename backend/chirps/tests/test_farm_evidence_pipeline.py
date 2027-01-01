from datetime import date

import farm_evidence_pipeline as pipeline


def sample_collection():
    historical = {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": 15.5,
        "requested_longitude": 48.2,
        "timezone": "Asia/Aden",
        "start_date": "2026-09-01",
        "end_date": "2026-11-29",
        "recency_status": "PAST_EXPECTED_PUBLICATION_DELAY",
        "units": {
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
        },
        "records": [],
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }
    soil = {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "evidence_class": "MODEL_ESTIMATE",
        "dataset_version": "2.0",
        "operational_recommendation_allowed": False,
    }
    return {
        "farm_id": "farm-01",
        "crop_code": "TOMATO",
        "assessment_date": "2026-12-17",
        "farm_context": {
            "latitude": 15.5,
            "longitude": 48.2,
            "timezone": "Asia/Aden",
            "planting_date_iso": "2026-10-01",
        },
        "sources": {
            "weather": {
                "status": "AVAILABLE",
                "evidence": {
                    "source_id": "open_meteo_forecast",
                    "timezone": "Asia/Aden",
                    "records": [
                        {
                            "date": "2026-12-17",
                            "et0_fao_evapotranspiration": 4.8,
                            "precipitation_sum": 0.0,
                        },
                        {
                            "date": "2026-12-18",
                            "et0_fao_evapotranspiration": 4.7,
                            "precipitation_sum": 1.0,
                        },
                        {
                            "date": "2026-12-19",
                            "et0_fao_evapotranspiration": 4.9,
                            "precipitation_sum": 0.0,
                        },
                    ],
                },
            },
            "historical_weather": {
                "status": "AVAILABLE",
                "evidence": historical,
            },
            "sentinel2": {
                "status": "AVAILABLE",
                "processed_scene": {
                    "status": "USABLE_SURFACE_INDICATORS",
                    "acquired_at": "2026-12-14T10:20:00Z",
                    "valid_pixel_count": 40,
                    "valid_pixel_fraction": 0.8,
                    "ndvi_median": 0.61,
                    "ndmi_median": 0.18,
                },
            },
            "soilgrids": {
                "status": "AVAILABLE",
                "evidence": soil,
            },
            "wapor": {
                "status": "CATALOGUE_AVAILABLE_SELECTION_REQUIRED",
                "mapsets": [],
            },
        },
    }


def test_build_assessment_payload_maps_only_compatible_collected_sources():
    payload, mapping = pipeline.build_assessment_payload(sample_collection())

    assert payload["farm"]["planting_date_iso"] == "2026-10-01"
    assert payload["weather"] == {
        "source_id": "open_meteo_forecast",
        "evidence_class": "FORECAST",
        "valid_date": "2026-12-17",
        "et0_mm_day": 4.8,
    }
    assert payload["historical_weather"]["source_id"] == (
        "open_meteo_era5_seamless_reanalysis"
    )
    assert payload["sentinel2"]["source_id"] == "copernicus_sentinel2_l2a"
    assert payload["soilgrids"]["dataset_version"] == "2.0"
    assert payload["wapor"] is None
    assert payload["calendar"] is None
    assert "weather" in mapping["mapped_sources"]
    assert "historical_weather" in mapping["mapped_sources"]
    assert "sentinel2" in mapping["mapped_sources"]
    assert "soilgrids" in mapping["mapped_sources"]
    assert any("wapor:" in item for item in mapping["retained_but_not_normalized"])
    assert any("calendar:" in item for item in mapping["retained_but_not_normalized"])


def test_build_assessment_payload_does_not_promote_stale_weather():
    collection = sample_collection()
    collection["sources"]["weather"]["status"] = "STALE"

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["weather"] is None
    assert not any(item == "weather" for item in mapping["mapped_sources"])
    assert "weather:SOURCE_NOT_CURRENT_QUALITY_AVAILABLE_OR_EXPECTED_SOURCE" in (
        mapping["retained_but_not_normalized"]
    )


def test_build_assessment_payload_defers_when_timezone_is_unresolved():
    collection = sample_collection()
    collection["farm_context"]["timezone"] = None

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload == {}
    assert mapping["status"] == "DEFERRED"
    assert mapping["reason"] == "FARM_TIMEZONE_UNRESOLVED"


def test_build_assessment_payload_defers_when_crop_code_is_missing():
    collection = sample_collection()
    collection["crop_code"] = None

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload == {}
    assert mapping["status"] == "DEFERRED"
    assert mapping["reason"] == "FARM_CROP_CODE_UNAVAILABLE"


def test_evaluate_pipeline_returns_collection_and_non_operational_assessment(monkeypatch):
    collection = sample_collection()
    captured = {}

    def fake_assess(payload):
        captured["payload"] = payload
        return {
            "overall_status": "INSUFFICIENT_ROOT_ZONE_STATE",
            "evidence": {
                "soil_capacity_reference": {
                    "status": "REFERENCE_ENVELOPE_AVAILABLE",
                    "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                    "crop_reference_sources": ["FAO56_REV1_2025"],
                    "outer_sensitivity_envelope": {
                        "lower_taw_mm": 90.0,
                        "upper_taw_mm": 120.0,
                    },
                },
                "root_zone_water_balance": {
                    "available": False,
                    "status": "UNAVAILABLE",
                },
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(pipeline, "assess_farm_evidence", fake_assess)
    result = pipeline.evaluate_farm_evidence(
        {
            "farm_id": "farm-01",
            "latitude": 15.5,
            "longitude": 48.2,
            "crop_code": "TOMATO",
            "timezone": "Asia/Aden",
        },
        date.fromisoformat("2026-12-17"),
        collector=lambda *args, **kwargs: collection,
    )

    assert result["assessment_status"] == "COMPLETED"
    assert result["assessment"]["overall_status"] == "INSUFFICIENT_ROOT_ZONE_STATE"
    assert result["forecast_water_balance"]["status"] == (
        "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    )
    assert len(result["forecast_water_balance"]["daily"]) == 3
    assert result["forecast_water_balance"]["daily"][0]["date"] == "2026-12-17"
    assert result["forecast_water_balance"]["operational_recommendation_allowed"] is False
    assert result["operational_recommendation_allowed"] is False
    assert captured["payload"]["farm"]["planting_date_iso"] == "2026-10-01"


def test_previous_day_state_replays_logged_irrigation_and_observed_rainfall():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-16",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 48.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["plot-water-state-2026-12-16"],
    }
    operations = [
        {
            "operation_id": "irrigation-operation-001",
            "farm_id": "farm-01",
            "plot_id": None,
            "type": "IRRIGATION",
            "occurred_at": "2026-12-17T08:00:00+03:00",
            "water_depth_mm": 20.0,
            "quantity_basis": "MEASURED",
        },
        {
            "operation_id": "rainfall-observation-001",
            "farm_id": "farm-01",
            "plot_id": None,
            "type": "OBSERVED_RAINFALL",
            "occurred_at": "2026-12-17T10:00:00+03:00",
            "water_depth_mm": 5.0,
            "quantity_basis": "MEASURED",
        },
    ]

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        {"evidence": {}},
        {"farm_id": "farm-01"},
        water_balance,
        operations,
    )

    assert result["status"] == "SENSITIVITY_ONLY"
    assert result["replayed_from_previous_day_state"] is True
    assert result["operation_log_used_count"] == 2
    first_day = result["daily"][0]
    assert first_day["date"] == "2026-12-17"
    assert first_day["effective_rainfall_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 5.0,
    }
    assert first_day["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 20.0,
    }
    assert first_day["effective_rainfall_source_ids"] == [
        "rainfall-observation-001"
    ]
    assert first_day["net_irrigation_source_ids"] == [
        "irrigation-operation-001"
    ]
    assert first_day["net_irrigation_quantity_bases"] == ["MEASURED"]
    assert first_day["effective_rainfall_quantity_bases"] == ["MEASURED"]
    assert result["operational_recommendation_allowed"] is False


def test_unquantified_irrigation_creates_wide_net_input_bound():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-16",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 48.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["plot-water-state-2026-12-16"],
    }
    operations = [{
        "operation_id": "irrigation-operation-unquantified",
        "farm_id": "farm-01",
        "plot_id": None,
        "type": "IRRIGATION",
        "occurred_at": "2026-12-17T08:00:00+03:00",
        "water_depth_mm": None,
        "quantity_basis": "NOT_QUANTIFIED",
    }]

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        {"evidence": {}},
        {"farm_id": "farm-01"},
        water_balance,
        operations,
    )

    assert result["daily"][0]["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 100.0,
    }
    assert result["daily"][0]["status"] == "UNCERTAIN_OR_INCOMPLETE_RANGE"


def test_same_day_operation_after_same_day_state_is_not_silently_replayed():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-17",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 48.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["plot-water-state-2026-12-17"],
    }
    operations = [{
        "operation_id": "irrigation-operation-same-day",
        "farm_id": "farm-01",
        "plot_id": None,
        "type": "IRRIGATION",
        "occurred_at": "2026-12-17T08:00:00+03:00",
        "water_depth_mm": 20.0,
        "quantity_basis": "MEASURED",
    }]

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        {"evidence": {}},
        {"farm_id": "farm-01"},
        water_balance,
        operations,
    )

    assert result["status"] == "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    assert result["initial_state_range_supplied"] is False
    assert result["operation_log_used_count"] == 1
    assert result["daily"][0]["date"] == "2026-12-17"
    assert result["daily"][0]["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 20.0,
    }


def test_stale_water_state_with_unreplayed_intervening_irrigation_is_deferred():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-14",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 30.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["stale-plot-water-state"],
    }
    operations = [{
        "operation_id": "irrigation-after-stale-state",
        "farm_id": "farm-01",
        "plot_id": None,
        "type": "IRRIGATION",
        "occurred_at": "2026-12-16T08:00:00+03:00",
        "water_depth_mm": 15.0,
        "quantity_basis": "MEASURED",
    }]

    assessment = {
        "evidence": {
            "soil_capacity_reference": {
                "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                "crop_reference_sources": ["FAO56_REV1_2025"],
                "outer_sensitivity_envelope": {
                    "lower_taw_mm": 90.0,
                    "upper_taw_mm": 120.0,
                },
            }
        }
    }
    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        assessment,
        {"farm_id": "farm-01"},
        water_balance,
        operations,
    )

    assert result["status"] == "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    assert result["initial_state_range_supplied"] is False
    assert result["operation_log_used_count"] == 0


def test_current_day_irrigation_is_used_even_when_initial_depletion_state_is_unavailable():
    collection = sample_collection()
    assessment = {
        "evidence": {
            "soil_capacity_reference": {
                "status": "REFERENCE_ENVELOPE_AVAILABLE",
                "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                "crop_reference_sources": ["FAO56_REV1_2025"],
                "outer_sensitivity_envelope": {
                    "lower_taw_mm": 90.0,
                    "upper_taw_mm": 120.0,
                },
            }
        }
    }
    operations = [{
        "operation_id": "irrigation-current-day-no-state",
        "farm_id": "farm-01",
        "plot_id": None,
        "type": "IRRIGATION",
        "occurred_at": "2026-12-17T08:00:00+03:00",
        "water_depth_mm": 10.0,
        "quantity_basis": "ESTIMATED",
    }]

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        assessment,
        {"farm_id": "farm-01"},
        None,
        operations,
    )

    assert result["status"] == "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
    assert result["daily"][0]["date"] == "2026-12-17"
    assert result["daily"][0]["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 120.0,
    }
    assert result["daily"][0]["net_irrigation_quantity_bases"] == ["ESTIMATED"]


def test_current_day_continuous_water_state_is_used_when_no_same_day_operation_exists():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-17",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 20.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["plot-water-state-2026-12-17"],
    }

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        {"evidence": {}},
        {"farm_id": "farm-01"},
        water_balance,
        [],
    )

    assert result["status"] == "SENSITIVITY_ONLY"
    assert result["initial_state_range_supplied"] is True
    assert result["replayed_from_previous_day_state"] is False
    assert result["daily"][0]["date"] == "2026-12-18"
    assert result["initial_depletion_range_mm"] == {
        "min": 20.0,
        "max": 20.0,
    }


def test_estimated_rainfall_is_not_promoted_and_estimated_irrigation_widens_to_full_taw():
    collection = sample_collection()
    water_balance = {
        "state_date": "2026-12-16",
        "continuity_status": "CONTINUOUS",
        "depletion_mm": 30.0,
        "total_available_water_mm": 100.0,
        "source_ids": ["plot-water-state-2026-12-16"],
    }
    operations = [
        {
            "operation_id": "estimated-rainfall-001",
            "farm_id": "farm-01",
            "plot_id": None,
            "type": "OBSERVED_RAINFALL",
            "occurred_at": "2026-12-17T07:00:00+03:00",
            "water_depth_mm": 5.0,
            "quantity_basis": "ESTIMATED",
        },
        {
            "operation_id": "estimated-irrigation-001",
            "farm_id": "farm-01",
            "plot_id": None,
            "type": "IRRIGATION",
            "occurred_at": "2026-12-17T08:00:00+03:00",
            "water_depth_mm": 10.0,
            "quantity_basis": "ESTIMATED",
        },
    ]

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        {"evidence": {}},
        {"farm_id": "farm-01"},
        water_balance,
        operations,
    )

    first_day = result["daily"][0]
    assert first_day["effective_rainfall_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 0.0,
    }
    assert first_day["effective_rainfall_source_ids"] == [
        "OPEN_METEO_RAW_PRECIPITATION_ZERO_TO_RAW_BOUND"
    ]
    assert first_day["estimated_rainfall_operation_source_ids_not_used"] == [
        "estimated-rainfall-001"
    ]
    assert first_day["net_irrigation_bound_mm"] == {
        "minimum": 0.0,
        "maximum": 100.0,
    }
    assert first_day["net_irrigation_quantity_bases"] == ["ESTIMATED"]
    assert result["estimated_rainfall_operations_not_used_count"] == 1


def test_pipeline_passes_complete_stage_adjusted_kc_into_forecast_sensitivity(monkeypatch):
    collection = sample_collection()
    collection["assessment_date"] = "2026-12-20"
    collection["sources"]["weather"]["evidence"]["records"] = [
        {
            "date": "2026-12-20",
            "et0_fao_evapotranspiration": 4.8,
            "precipitation_sum": 0.0,
        },
        {
            "date": "2026-12-21",
            "et0_fao_evapotranspiration": 4.7,
            "precipitation_sum": 1.0,
        },
    ]
    climate_adjusted = {
        "farm_id": "farm-01",
        "assessment_date": "2026-12-20",
        "crop_code": "TOMATO",
        "status": "PARTIALLY_ADJUSTED",
        "catalog_id": "ROOTPULSE_FAO56_REV1_2025_REFERENCE",
        "reference_only": True,
        "operational_use_allowed": False,
        "mid_season_status": "ADJUSTED",
        "late_season_status": "LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY",
        "mid_season_climate_evidence": {
            "stage_code": "MID_SEASON",
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "MODEL_ESTIMATE",
            "stage_period": {
                "valid_day_count": 40,
                "expected_observed_day_count": 40,
                "coverage_fraction": 1.0,
            },
        },
        "late_season_climate_evidence": None,
        "adjustment": {
            "reference_edition": "FAO56_REVISED_2025",
            "equation_kc_mid": "FAO56_REV1_2025_EQ_6_16",
            "equation_kc_end": "FAO56_REV1_2025_EQ_6_19",
            "wind_conversion": "FAO56_REV1_2025_EQ_3_50_LOG_PROFILE_10M_TO_2M",
            "operational_use_allowed": False,
            "kc_mid_adjusted_range": {
                "min": 1.2, "max": 1.25, "units": "dimensionless"
            },
            "kc_end_adjusted_range": None,
        },
    }

    def fake_assess(payload):
        return {
            "overall_status": "INSUFFICIENT_ROOT_ZONE_STATE",
            "evidence": {
                "soil_capacity_reference": {
                    "status": "REFERENCE_ENVELOPE_AVAILABLE",
                    "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                    "crop_reference_sources": ["FAO56_REV1_2025"],
                    "outer_sensitivity_envelope": {
                        "lower_taw_mm": 90.0,
                        "upper_taw_mm": 120.0,
                    },
                },
                "climate_adjusted_crop_coefficients": climate_adjusted,
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(pipeline, "assess_farm_evidence", fake_assess)
    result = pipeline.evaluate_farm_evidence(
        {
            "farm_id": "farm-01",
            "latitude": 15.5,
            "longitude": 48.2,
            "crop_code": "TOMATO",
            "timezone": "Asia/Aden",
        },
        date.fromisoformat("2026-12-20"),
        collector=lambda *args, **kwargs: collection,
    )

    forecast = result["forecast_water_balance"]
    assert forecast["climate_adjusted_kc_context_supplied"] is True
    assert forecast["climate_adjusted_kc_context_applied"] is True
    assert forecast["daily"][0]["date"] == "2026-12-20"
    assert forecast["daily"][0]["kc_adjustment_status"] == (
        "MID_SEASON_KCMID_CLIMATE_ADJUSTED"
    )
    assert forecast["daily"][0]["kc_applied_range"] == {
        "min": 1.2, "max": 1.25
    }
    assert forecast["operational_recommendation_allowed"] is False

def test_pipeline_rejects_climate_adjusted_kc_from_another_farm():
    collection = sample_collection()
    assessment = {
        "evidence": {
            "soil_capacity_reference": {
                "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                "crop_reference_sources": ["FAO56_REV1_2025"],
                "outer_sensitivity_envelope": {
                    "lower_taw_mm": 90.0,
                    "upper_taw_mm": 120.0,
                },
            },
            "climate_adjusted_crop_coefficients": {
                "farm_id": "different-farm",
                "assessment_date": "2026-12-17",
                "status": "FULLY_ADJUSTED",
            },
        }
    }

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        assessment,
        {"farm_id": "farm-01"},
        None,
        [],
    )

    assert result["climate_adjusted_kc_context_supplied"] is False
    assert result["climate_adjusted_kc_context_applied"] is False
    assert result["climate_adjusted_kc_context_rejected_reason"] == (
        "CLIMATE_ADJUSTED_KC_FARM_OR_ASSESSMENT_DATE_MISMATCH"
    )
    assert result["operational_recommendation_allowed"] is False


def attach_wapor_rsm(collection, *, unit="%", mean=0.65, mapset="L1-RSM-D",
                     scale_factor=0.001, valid_pixels=8, valid_fraction=0.8,
                     coverage=0.95, quality="SPATIAL_SUPPORT_AVAILABLE",
                     period_end="2026-12-10"):
    collection["sources"]["wapor"] = {
        "provider": "FAO",
        "dataset": "WaPOR v3",
        "status": "AVAILABLE",
        "polygon_summary": {
            "source_id": "fao_wapor_v3_l1" if mapset.startswith("L1-") else "fao_wapor_v3_l2",
            "mapset_code": mapset,
            "raster_code": "WAPOR-3." + mapset + ".2026-12-D1",
            "period_code": "2026-12-D1",
            "variable": mapset.split("-")[1],
            "unit": unit,
            "scale_factor": scale_factor,
            "statistics": {"mean": mean, "median": mean},
            "temporal_support": {
                "start_date": "2026-12-01",
                "end_date": period_end,
                "period_code": "2026-12-D1",
            },
            "valid_pixel_count": valid_pixels,
            "valid_pixel_fraction": valid_fraction,
            "geometry_coverage_fraction": coverage,
            "quality_status": quality,
            "not_direct_root_zone_measurement": True,
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
        },
    }


def test_build_assessment_payload_maps_supported_wapor_rsm_percentage():
    collection = sample_collection()
    attach_wapor_rsm(collection)

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"]["relative_moisture_percent"] == 65.0
    assert payload["wapor"]["spatial_resolution_m"] == 300.0
    assert payload["wapor"]["period_end"] == "2026-12-10"
    assert payload["wapor"]["not_direct_root_zone_measurement"] is True
    assert "wapor" in mapping["mapped_sources"]


def test_build_assessment_payload_normalizes_dimensionless_wapor_rsm_fraction():
    collection = sample_collection()
    attach_wapor_rsm(collection, unit="1", mean=0.65, mapset="L2-RSM-D")

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"]["relative_moisture_percent"] == 65.0
    assert payload["wapor"]["spatial_resolution_m"] == 100.0
    assert payload["wapor"]["normalization"] == "WAPOR_RSM_NORMALIZED_FRACTION_MULTIPLIED_BY_100"
    assert "wapor" in mapping["mapped_sources"]


def test_build_assessment_payload_does_not_promote_wapor_aeti_to_soil_moisture():
    collection = sample_collection()
    attach_wapor_rsm(collection, mapset="L1-AETI-D")

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor" not in mapping["mapped_sources"]
    assert "wapor:SELECTED_PRODUCT_IS_NOT_SUPPORTED_DEKADAL_RSM" in (
        mapping["retained_but_not_normalized"]
    )


def test_build_assessment_payload_rejects_wapor_without_temporal_support():
    collection = sample_collection()
    attach_wapor_rsm(collection)
    collection["sources"]["wapor"]["polygon_summary"]["temporal_support"] = None

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor:TEMPORAL_SUPPORT_METADATA_MISSING" in (
        mapping["retained_but_not_normalized"]
    )


def test_build_assessment_payload_rejects_wapor_with_insufficient_polygon_support():
    collection = sample_collection()
    attach_wapor_rsm(collection, valid_pixels=2, valid_fraction=0.4, coverage=0.5)

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor:INSUFFICIENT_VALID_PIXELS" in (
        mapping["retained_but_not_normalized"]
    )


def test_build_assessment_payload_rejects_ambiguous_wapor_units_and_future_periods():
    collection = sample_collection()
    attach_wapor_rsm(collection, unit="unknown-unit")

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor:RSM_UNIT_NOT_RECOGNIZED" in mapping["retained_but_not_normalized"]

    attach_wapor_rsm(collection, period_end="2026-12-18")
    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor:PERIOD_END_AFTER_ASSESSMENT_OR_INVALID" in (
        mapping["retained_but_not_normalized"]
    )


def test_build_assessment_payload_accepts_explicit_percent_with_identity_scale():
    collection = sample_collection()
    attach_wapor_rsm(collection, unit="%", mean=65.0, scale_factor=1.0)

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"]["relative_moisture_percent"] == 65.0
    assert payload["wapor"]["normalization"] == "PUBLISHED_PERCENT_IDENTITY_SCALE"
    assert "wapor" in mapping["mapped_sources"]


def test_build_assessment_payload_rejects_wapor_source_id_mismatched_to_mapset():
    collection = sample_collection()
    attach_wapor_rsm(collection)
    collection["sources"]["wapor"]["polygon_summary"]["source_id"] = "fao_wapor_v3_l2"

    payload, mapping = pipeline.build_assessment_payload(collection)

    assert payload["wapor"] is None
    assert "wapor:SOURCE_ID_DOES_NOT_MATCH_MAPSET" in (
        mapping["retained_but_not_normalized"]
    )



def test_forecast_deferral_preserves_required_soilgrids_quality_conflict():
    collection = sample_collection()
    assessment = {
        "evidence": {
            "soil_capacity_reference": {
                "status": "REFERENCE_ENVELOPE_UNAVAILABLE",
                "soilgrids_source_id": "isric_soilgrids_v2_wcs_water_retention",
                "outer_sensitivity_envelope": {
                    "lower_taw_mm": None,
                    "upper_taw_mm": None,
                    "lower_bound": {
                        "quality_conflict_layers": ["30-60cm"],
                    },
                    "upper_bound": {
                        "quality_conflict_layers": ["30-60cm"],
                    },
                },
                "quality_conflict_layers": ["30-60cm"],
            },
        },
    }

    result = pipeline._forecast_water_balance_sensitivity(
        collection,
        assessment,
        {"farm_id": "farm-01"},
        None,
        [],
    )

    assert result == {
        "status": "DEFERRED",
        "reason": "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_ROOT_DEPTH",
        "quality_conflict_layers": ["30-60cm"],
    }


def test_build_assessment_payload_maps_available_dem_terrain_without_promotion():
    collection = sample_collection()
    terrain = {
        "source": {
            "source_id": "nasa_srtm_gl1_v003",
            "dataset": "NASA SRTM Global 1 arc-second",
            "version": "003",
            "citation": "NASA SRTMGL1 V003 DOI 10.5067/MEaSUREs/SRTM/SRTMGL1.003",
            "vertical_datum": "EGM96 geoid",
            "license_or_terms": "NASA open data attribution",
        },
        "status": "AVAILABLE",
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "geometry_type": "Polygon",
        "horizontal_crs": "EPSG:4326",
        "vertical_unit": "m",
        "vertical_datum": "EGM96 geoid",
        "nominal_spatial_resolution_m": 30.0,
        "valid_pixel_count": 100,
        "inside_pixel_count": 100,
        "valid_pixel_fraction": 1.0,
        "geometry_coverage_fraction": 1.0,
        "elevation_m": {"minimum": 10, "median": 20, "mean": 21, "maximum": 30},
        "slope_degrees": {"minimum": 2, "median": 5, "p90": 8, "maximum": 10},
        "slope_percent": {"median": 8.7489, "p90": 14.0541, "maximum": 17.6327},
        "operational_recommendation_allowed": False,
    }
    collection["sources"]["terrain"] = {
        "status": "AVAILABLE",
        "evidence": terrain,
    }
    payload, mapping = pipeline.build_assessment_payload(collection)
    assert payload["terrain"]["source"]["source_id"] == "nasa_srtm_gl1_v003"
    assert "terrain" in mapping["mapped_sources"]



def attach_wapor_context_products(collection):
    collection["sources"]["wapor"]["additional_products"] = {
        "aeti": {"status": "AVAILABLE", "mapset_code": "L2-AETI-D", "polygon_summary": {
            "source_id": "fao_wapor_v3_l2", "mapset_code": "L2-AETI-D", "variable": "AETI",
            "raster_code": "WAPOR-3.L2-AETI-D.2026-12-D1", "period_code": "2026-12-D1",
            "unit": "mm/day", "measure_caption": "Actual Evapotranspiration and Interception",
            "statistics": {"mean": 2.0, "median": 1.8},
            "temporal_support": {"start_date": "2026-12-01", "end_date": "2026-12-10", "period_code": "2026-12-D1"},
            "valid_pixel_count": 8, "valid_pixel_fraction": 0.8,
            "geometry_coverage_fraction": 0.95, "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        }},
        "gbwp": {"status": "AVAILABLE", "mapset_code": "L2-GBWP-S", "polygon_summary": {
            "source_id": "fao_wapor_v3_l2", "mapset_code": "L2-GBWP-S", "variable": "GBWP",
            "raster_code": "WAPOR-3.L2-GBWP-S.2026-S1", "period_code": "2026-S1",
            "unit": "kg/m3", "measure_caption": "Gross Biomass Water Productivity",
            "statistics": {"mean": 1.2, "median": 1.1},
            "temporal_support": {"start_date": "2026-01-01", "end_date": "2026-06-30", "period_code": "2026-S1"},
            "valid_pixel_count": 8, "valid_pixel_fraction": 0.8,
            "geometry_coverage_fraction": 0.95, "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        }},
    }


def test_build_assessment_payload_maps_wapor_aeti_and_gbwp_separately():
    collection = sample_collection()
    attach_wapor_context_products(collection)
    payload, mapping = pipeline.build_assessment_payload(collection)
    assert payload["wapor_aeti"]["mean_mm_day"] == 2.0
    assert payload["wapor_aeti"]["period_depth_mm"] == 20.0
    assert payload["wapor_aeti"]["includes_interception"] is True
    assert payload["wapor_gbwp"]["mean_kg_m3"] == 1.2
    assert payload["wapor_gbwp"]["metric_semantics"] == "GROSS_BIOMASS_WATER_PRODUCTIVITY_NOT_CROP_YIELD"
    assert "wapor_aeti" in mapping["mapped_sources"]
    assert "wapor_gbwp" in mapping["mapped_sources"]


def test_wapor_aeti_rejects_non_daily_units_and_gbwp_rejects_wrong_semantics():
    collection = sample_collection()
    attach_wapor_context_products(collection)
    collection["sources"]["wapor"]["additional_products"]["aeti"]["polygon_summary"]["unit"] = "mm"
    collection["sources"]["wapor"]["additional_products"]["gbwp"]["polygon_summary"]["measure_caption"] = "Net Primary Production"
    payload, mapping = pipeline.build_assessment_payload(collection)
    assert payload["wapor_aeti"] is None
    assert payload["wapor_gbwp"] is None
    assert "wapor_aeti:UNIT_NOT_RECOGNIZED_AS_MM_PER_DAY" in mapping["retained_but_not_normalized"]
    assert "wapor_gbwp:MEASURE_SEMANTICS_NOT_DECLARED" in mapping["retained_but_not_normalized"]
