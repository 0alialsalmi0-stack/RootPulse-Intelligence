from fastapi.testclient import TestClient

import api


def assessment_payload():
    return {
        "farm": {
            "farm_id": "farm-api-01",
            "crop_code": "TOMATO",
            "timezone": "Asia/Aden",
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
