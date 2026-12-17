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
    assert len(result["forecast_water_balance"]["daily"]) == 2
    assert result["forecast_water_balance"]["daily"][0]["date"] == "2026-12-18"
    assert result["forecast_water_balance"]["operational_recommendation_allowed"] is False
    assert result["operational_recommendation_allowed"] is False
    assert captured["payload"]["farm"]["planting_date_iso"] == "2026-10-01"
