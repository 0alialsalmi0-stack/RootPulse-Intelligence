from fastapi.testclient import TestClient

import api


def assessment_payload():
    return {
        "farm": {
            "farm_id": "farm-api-01",
            "crop_code": "TOMATO",
            "timezone": "Asia/Aden",
            "latitude": 15.5,
            "longitude": 48.2,
        },
        "assessment_date": "2026-12-17",
        "weather": {
            "source_id": "open_meteo_forecast",
            "evidence_class": "FORECAST",
            "valid_date": "2026-12-17",
            "et0_mm_day": 5.2,
        },
        "water_balance": {
            "state_date": "2026-12-17",
            "continuity_status": "CONTINUOUS",
            "depletion_mm": 62,
            "total_available_water_mm": 100,
            "readily_available_water_mm": 50,
        },
        "operations": [],
        "sentinel2": {
            "source_id": "sentinel2_scene_01",
            "acquired_at": "2026-12-14T10:20:00Z",
            "status": "USABLE_SURFACE_INDICATORS",
            "valid_pixel_count": 40,
            "valid_pixel_fraction": 0.8,
            "ndvi_median": 0.61,
            "ndmi_median": 0.18,
        },
        "wapor": {
            "source_id": "wapor_l1_rsm_2026_12",
            "period_end": "2026-12-15",
            "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
            "relative_moisture_percent": 42,
            "valid_pixel_count": 4,
            "valid_pixel_fraction": 0.75,
            "spatial_resolution_m": 300,
            "not_direct_root_zone_measurement": True,
        },
        "calendar": {
            "source_id": "fao_yemen_reference",
            "crop_code": "TOMATO",
            "zone_id": "HADHRAMAUT_EASTERN_PLATEAU",
            "growth_stage_code": "MID_SEASON",
            "date_precision": "MONTH",
            "evidence_class": "HISTORICAL_REFERENCE",
        },
    }


def historical_weather_payload():
    records = [
        {
            "date": "2026-12-01",
            "record_status": "COMPLETE",
            "precipitation_sum": 2.5,
            "et0_fao_evapotranspiration": 4.0,
        },
        {
            "date": "2026-12-02",
            "record_status": "COMPLETE",
            "precipitation_sum": 1.5,
            "et0_fao_evapotranspiration": 4.2,
        },
    ]
    return {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": 15.5,
        "requested_longitude": 48.2,
        "timezone": "Asia/Aden",
        "start_date": "2026-12-01",
        "end_date": "2026-12-02",
        "recency_status": "PAST_EXPECTED_PUBLICATION_DELAY",
        "units": {
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
        },
        "records": records,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }


def soilgrids_payload():
    depths = (
        "0-5cm", "5-15cm", "15-30cm",
        "30-60cm", "60-100cm", "100-200cm",
    )

    def property_data(interpretation, values):
        return {
            "interpretation": interpretation,
            "units": "m3/m3",
            "depth_intervals": {
                depth: {
                    "status": "AVAILABLE",
                    "quantiles": {
                        quantile: {
                            "status": "AVAILABLE",
                            "value_m3_m3": value,
                        }
                        for quantile, value in zip(
                            ("Q0.05", "Q0.5", "Q0.95"), values
                        )
                    },
                }
                for depth in depths
            },
        }

    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "dataset_version": "2.0",
        "evidence_class": "MODEL_ESTIMATE",
        "geometry_type": "Point",
        "spatial_resolution": "Read from WCS GeoTIFF",
        "operational_recommendation_allowed": False,
        "properties": {
            "wv0033": property_data(
                "field_capacity_reference_at_33_kPa", (0.20, 0.30, 0.40)
            ),
            "wv1500": property_data(
                "wilting_point_reference_at_1500_kPa", (0.10, 0.15, 0.20)
            ),
        },
        "hydraulic_consistency_by_depth": {
            depth: {"status": "CONSISTENT_WV0033_ABOVE_WV1500"}
            for depth in depths
        },
    }


def enable_dev_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_farm_evidence_assessment_endpoint_returns_farm_scoped_context(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=assessment_payload(),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["data"]["farm_id"] == "farm-api-01"
    assert body["data"]["assessment_status"] == "ROOT_ZONE_BALANCE_AT_TRIGGER"
    assert body["operational_recommendation_allowed"] is False
    assert body["data"]["cross_source_policy"]["provider_values_averaged"] is False


def test_farm_evidence_assessment_endpoint_rejects_invalid_farm_timezone(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["farm"]["timezone"] = "Not/A_Timezone"
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "invalid_farm_evidence_assessment"


def test_farm_evidence_assessment_endpoint_rejects_unknown_top_level_fields(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["unreviewed_decision_flag"] = True
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )
    assert response.status_code == 422


def test_farm_evidence_assessment_endpoint_requires_authentication_outside_dev(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=assessment_payload(),
    )
    assert response.status_code == 503

def test_farm_evidence_assessment_endpoint_accepts_soilgrids_without_operational_promotion(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["soilgrids"] = soilgrids_payload()

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["evidence"]["soilgrids"]["available"] is True
    assert body["evidence"]["soilgrids"]["root_zone_taw_calculated"] is False
    assert body["evidence"]["soil_capacity_reference"]["status"] == "REFERENCE_ENVELOPE_AVAILABLE"
    assert body["evidence"]["soil_capacity_reference"]["operational_use_allowed"] is False
    assert body["cross_source_policy"]["soilgrids_used_as_field_measurement"] is False

def test_farm_evidence_assessment_endpoint_accepts_historical_daily_weather(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["historical_weather"] = historical_weather_payload()

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )

    assert response.status_code == 200
    body = response.json()["data"]
    history = body["evidence"]["historical_weather"]
    assert history["available"] is True
    assert history["daily_water_balance_usable_record_count"] == 2
    assert history["raw_precipitation_is_effective_rainfall"] is False
    assert body["cross_source_policy"]["historical_reanalysis_used_as_weather_station"] is False

def test_farm_evidence_assessment_endpoint_uses_saved_planting_date_for_stage(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["assessment_date"] = "2026-11-20"
    payload["farm"]["planting_date_iso"] = "2026-10-01"
    payload["sentinel2"]["acquired_at"] = "2026-11-19T10:20:00Z"
    payload["wapor"]["period_end"] = "2026-11-15"

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )

    assert response.status_code == 200
    phenology = response.json()["data"]["evidence"]["crop_phenology"]
    assert phenology["status"] == "STAGE_RESOLVED"
    assert phenology["resolved_stage_code"] == "DEVELOPMENT"

def test_combined_farm_evidence_evaluate_endpoint_calls_pipeline(monkeypatch):
    enable_dev_auth(monkeypatch)
    captured = {}

    def fake_evaluate(farm, assessment_date, forecast_days, operations, water_balance):
        captured["farm"] = farm
        captured["assessment_date"] = assessment_date
        captured["forecast_days"] = forecast_days
        captured["operations"] = operations
        captured["water_balance"] = water_balance
        return {
            "collection": {"farm_id": farm["farm_id"]},
            "assessment": None,
            "assessment_mapping": {
                "status": "DEFERRED",
                "reason": "FARM_TIMEZONE_UNRESOLVED",
            },
            "assessment_status": "DEFERRED",
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(api, "evaluate_farm_evidence", fake_evaluate)
    body = {
        "farm": {
            "farm_id": "farm-evaluate-01",
            "latitude": 15.5,
            "longitude": 48.2,
            "crop_code": "TOMATO",
            "planting_date_iso": "2026-10-01",
        },
        "assessment_date": "2026-12-17",
        "forecast_days": 7,
        "operations": [],
    }

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/evaluate",
        json=body,
    )

    assert response.status_code == 200
    assert captured["farm"]["planting_date_iso"] == "2026-10-01"
    assert captured["forecast_days"] == 7
    assert captured["operations"] == []
    assert captured["water_balance"] is None
    assert response.json()["data"]["assessment_status"] == "DEFERRED"
    assert response.json()["operational_recommendation_allowed"] is False


def test_combined_farm_evidence_evaluate_endpoint_rejects_unknown_fields(monkeypatch):
    enable_dev_auth(monkeypatch)
    body = {
        "farm": {
            "farm_id": "farm-evaluate-02",
            "latitude": 15.5,
            "longitude": 48.2,
            "crop_code": "TOMATO",
            "unexpected": "not allowed",
        },
        "assessment_date": "2026-12-17",
    }

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/evaluate",
        json=body,
    )

    assert response.status_code == 422

def test_assessment_api_returns_non_operational_climate_adjusted_kc_status(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["assessment_date"] = "2026-11-20"
    payload["farm"]["planting_date_iso"] = "2026-10-01"
    payload["sentinel2"]["acquired_at"] = "2026-11-19T10:20:00Z"
    payload["wapor"]["period_end"] = "2026-11-15"

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )

    assert response.status_code == 200
    result = response.json()["data"]
    adjustment = result["evidence"]["climate_adjusted_crop_coefficients"]
    assert adjustment["status"] == "MID_SEASON_CLIMATE_NOT_COMPLETE"
    assert adjustment["farm_id"] == payload["farm"]["farm_id"]
    assert adjustment["assessment_date"] == payload["assessment_date"]
    assert adjustment["adjustment"] is None
    assert adjustment["operational_use_allowed"] is False
    assert result["cross_source_policy"]["climate_adjusted_kc_used_as_operational_value"] is False


def terrain_evidence_payload():
    return {
        "source": {
            "source_id": "nasa_srtm_gl1_v003",
            "dataset": "NASA SRTM Global 1 arc-second",
            "version": "003",
            "citation": "NASA SRTMGL1 V003 DOI 10.5067/MEaSUREs/SRTM/SRTMGL1.003",
            "license_or_terms": "NASA open data; retain attribution",
            "vertical_datum": "EGM96 geoid",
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
        "elevation_m": {
            "minimum": 10.0,
            "median": 20.0,
            "mean": 21.0,
            "maximum": 30.0,
        },
        "slope_degrees": {
            "minimum": 2.0,
            "median": 5.0,
            "p90": 8.0,
            "maximum": 10.0,
        },
        "slope_percent": {
            "median": 8.7489,
            "p90": 14.0541,
            "maximum": 17.6327,
        },
        "operational_recommendation_allowed": False,
    }


def test_farm_evidence_assessment_includes_traceable_dem_terrain(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    payload["terrain"] = terrain_evidence_payload()
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )
    assert response.status_code == 200
    terrain = response.json()["data"]["evidence"]["terrain"]
    assert terrain["available"] is True
    assert terrain["source_id"] == "nasa_srtm_gl1_v003"
    assert terrain["slope_percent"]["median"] == 8.7489
    assert terrain["flash_flood_risk_assessed"] is False
    assert terrain["operational_recommendation_allowed"] is False


def test_farm_evidence_assessment_rejects_conflicting_dem_slope_units(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = assessment_payload()
    terrain = terrain_evidence_payload()
    terrain["slope_percent"]["median"] = 80.0
    payload["terrain"] = terrain
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/assess",
        json=payload,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "invalid_farm_evidence_assessment"
