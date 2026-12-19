from fastapi.testclient import TestClient

import api


def enable_dev_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_srtm_catchment_endpoint_uses_server_pipeline_and_returns_non_operational_result(monkeypatch, tmp_path):
    enable_dev_auth(monkeypatch)
    monkeypatch.setenv("ROOTPULSE_TERRAIN_CACHE_DIR", str(tmp_path))
    captured = {}

    def fake_pipeline(**kwargs):
        captured.update(kwargs)
        return {
            "status": "AVAILABLE",
            "download": {"source_id": "nasa_srtm_gl1_v003", "product": "SRTMGL1.003",
                         "tile_count": 1, "requested_bbox_wgs84": [48, 14, 48.1, 14.1]},
            "projected_dem": {"crs": "EPSG:32639", "width": 10, "height": 10},
            "hydrology": {
                "catchment_geojson": {"type": "Polygon", "coordinates": []},
                "stream_network_geojson": {"type": "FeatureCollection", "features": []},
            },
            "raster_outputs": {"flow_direction_d8": "/private/path/flow.tif"},
        }

    monkeypatch.setattr(api, "run_srtm_catchment_pipeline", fake_pipeline)
    response = TestClient(api.app).post(
        "/v1/hydrology/srtm/catchment/analyze",
        json={
            "analysis_bbox_wgs84": [48, 14, 48.1, 14.1],
            "outlet_wgs84": [48.05, 14.05],
            "channel_threshold_km2": 0.5,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert captured["target_crs"] == "EPSG:32639"
    assert captured["max_snap_distance_m"] == 300
    assert body["data"]["hydrology"]["catchment_geojson"]["type"] == "Polygon"
    assert body["data"]["raster_artifact_names"] == ["flow_direction_d8"]
    assert "private/path" not in response.text
    assert body["operational_flood_warning_allowed"] is False
    assert body["operational_irrigation_recommendation_allowed"] is False


def test_srtm_catchment_endpoint_rejects_invalid_bbox(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/hydrology/srtm/catchment/analyze",
        json={
            "analysis_bbox_wgs84": [48, 14, 48, 14.1],
            "outlet_wgs84": [48.05, 14.05],
            "channel_threshold_km2": 0.5,
        },
    )
    assert response.status_code == 422


def test_flash_flood_api_endpoint_preserves_not_assessed_without_local_rule(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/hydrology/flash-flood/screen",
        json={
            "intervals": [
                {"interval_start_utc": "2026-09-01T00:00:00Z",
                 "interval_end_utc": "2026-09-01T00:30:00Z", "precipitation_mm_30min": 3.0,
                 "valid_area_fraction": 1.0, "spatial_support": "CATCHMENT_AREAL_MEAN",
                 "catchment_id": "WADI_01", "source_id": "gpm_imerg_final_half_hourly_v07",
                 "product_id": "GPM_3IMERGHH", "run_type": "FINAL"},
                {"interval_start_utc": "2026-09-01T00:30:00Z",
                 "interval_end_utc": "2026-09-01T01:00:00Z", "precipitation_mm_30min": 4.0,
                 "valid_area_fraction": 1.0, "spatial_support": "CATCHMENT_AREAL_MEAN",
                 "catchment_id": "WADI_01", "source_id": "gpm_imerg_final_half_hourly_v07",
                 "product_id": "GPM_3IMERGHH", "run_type": "FINAL"},
            ],
            "rainfall_source": {
                "source_id": "gpm_imerg_final_half_hourly_v07",
                "product_id": "GPM_3IMERGHH",
                "evidence_class": "REMOTE_SENSING_ESTIMATE",
                "spatial_support": "CATCHMENT_AREAL_MEAN",
                "catchment_id": "WADI_01",
                "run_type": "FINAL",
            },
            "catchment": {"catchment_id": "WADI_01", "area_km2": 10.0},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["data"]["status"] == "NOT_ASSESSED_NO_LOCAL_TRIGGER_RULE"
    assert body["data"]["rainfall_metrics"]["maximum_30min_intensity_mm_h"] == 8.0
    assert body["official_emergency_warning"] is False


def test_graphiola_api_is_context_screen_only(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/crop-health/graphiola/context",
        json={
            "records": [
                {"date": "2026-06-01", "air_temperature_c": 34,
                 "heavy_dew_or_leaf_wetness_observed": True}
            ],
            "region_code": "YEMEN_SOUTHERN_COASTAL_PLAINS",
            "cultivar_name": "Shahree",
            "source": {"source_id": "local_station", "evidence_class": "MEASURED"},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["diagnosis"] is False
    assert body["disease_probability"] is None
    assert body["data"]["environmental_context_match_days"] == 1


def test_red_palm_weevil_api_requires_verified_observation_for_referral(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/crop-health/red-palm-weevil/surveillance",
        json={
            "observations": [
                {"observation_type": "weather_suitable", "observed_on": "2026-06-01",
                 "source_reference": "forecast"}
            ]
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "NO_VERIFIED_SURVEILLANCE_TRIGGER"
    assert response.json()["pesticide_recommendation"] is False


def test_new_scientific_endpoints_remain_protected(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)
    response = TestClient(api.app).post(
        "/v1/hydrology/flash-flood/screen",
        json={"intervals": [], "rainfall_source": {}, "catchment": {}},
    )
    assert response.status_code == 503



def test_imerg_basin_aggregation_api_returns_catchment_area_mean(monkeypatch):
    enable_dev_auth(monkeypatch)
    captured = {}

    def fake_fetch(geometry, **kwargs):
        captured.update(kwargs)
        return {
            "source_id": "gpm_imerg_final_half_hourly_v07",
            "product_id": "GPM_3IMERGHH",
            "spatial_support": "CATCHMENT_AREAL_MEAN",
            "catchment_id": "WADI_01",
            "evidence": {
                "status": "AVAILABLE",
                "precipitation_mm_30min": 2.5,
                "valid_area_fraction": 1.0,
            },
        }

    monkeypatch.setattr(api, "fetch_gpm_imerg_basin_half_hourly", fake_fetch)
    response = TestClient(api.app).post(
        "/v1/hydrology/imerg/basin/aggregate",
        json={
            "basin_geometry": {
                "type": "Polygon",
                "coordinates": [[[49, 14], [49.1, 14], [49.1, 14.1], [49, 14.1], [49, 14]]],
            },
            "catchment_id": "WADI_01",
            "target_start": "2026-09-01T00:00:00Z",
            "run_type": "FINAL",
            "max_lag_hours": 0,
        },
    )
    assert response.status_code == 200
    assert captured["catchment_id"] == "WADI_01"
    assert response.json()["data"]["spatial_support"] == "CATCHMENT_AREAL_MEAN"
    assert response.json()["raw_precipitation_is_effective_rainfall"] is False



def test_yemen_reference_api_does_not_transfer_crop_data_between_regions(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/references/yemen/resolve",
        json={
            "crop_code": "SORGHUM",
            "region_code": "YEMEN_SOUTHERN_HIGHLANDS",
            "season_code": "RAIN_SEASON_DEPENDENT",
            "cultivar_scope": "LOCAL_EARLY_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "NOT_ASSESSED_NO_SCOPE_MATCH"
    assert data["operational_thresholds_available"] is False



def test_local_yemen_pest_apis_keep_species_and_region_scope(monkeypatch):
    enable_dev_auth(monkeypatch)
    client = TestClient(api.app)
    fruit_fly = client.post(
        "/v1/agronomy/crop-health/bactrocera-zonata/surveillance",
        json={
            "crop_code": "MANGO",
            "region_code": "LAHIJ_GOVERNORATE",
            "observed_on": "2026-09-10",
            "trap_capture_count": 4,
            "species_identified": True,
            "source_reference": "identified trap report",
        },
    )
    assert fruit_fly.status_code == 200
    assert fruit_fly.json()["data"]["status"] == "VERIFIED_TRAP_SURVEILLANCE_TRIGGER"
    assert fruit_fly.json()["pesticide_recommendation"] is False

    coffee = client.post(
        "/v1/agronomy/crop-health/coffee-berry-moth/differential",
        json={
            "region_code": "YEMEN_IBB_PROJECT_AREA",
            "local_symptom_label": "Khariz",
            "verified_cause": None,
            "source_reference": "farmer observation",
        },
    )
    assert coffee.status_code == 200
    assert coffee.json()["data"]["status"] == "NOT_ASSESSED_AMBIGUOUS_LOCAL_SYMPTOM"

    sorghum = client.post(
        "/v1/agronomy/crop-health/sorghum/early-pest-surveillance",
        json={
            "region_code": "FORMER_PDR_YEMEN_STUDY_SCOPE",
            "days_after_sowing": 14,
        },
    )
    assert sorghum.status_code == 200
    assert sorghum.json()["data"]["status"] == "EARLY_STAGE_SURVEILLANCE_WINDOW_REPORTED"
    assert sorghum.json()["pesticide_recommendation"] is False
