from fastapi.testclient import TestClient

import api


def payload():
    return {
        "farm": {
            "farm_id": "farm-001",
            "latitude": 15.5,
            "longitude": 48.2,
            "timezone": "Asia/Aden",
            "crop_code": "TOMATO",
        },
        "assessment_date": "2026-12-17",
        "forecast_days": 7,
    }


def enable_dev_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_collect_endpoint_uses_saved_farm_context_without_extra_farmer_fields(monkeypatch):
    enable_dev_auth(monkeypatch)
    calls = []

    def fake_collect(farm, assessment_date, forecast_days):
        calls.append((farm, assessment_date, forecast_days))
        return {
            "farm_id": farm["farm_id"],
            "sources": {
                "weather": {"status": "AVAILABLE"},
                "sentinel2": {"status": "DEFERRED"},
                "wapor": {"status": "CATALOGUE_AVAILABLE_SELECTION_REQUIRED"},
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(api, "collect_farm_evidence", fake_collect)
    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/collect",
        json=payload(),
    )

    assert response.status_code == 200
    assert response.json()["data"]["farm_id"] == "farm-001"
    assert response.json()["operational_recommendation_allowed"] is False
    assert calls[0][0]["latitude"] == 15.5
    assert calls[0][1].isoformat() == "2026-12-17"
    assert calls[0][2] == 7


def test_collect_endpoint_requires_existing_api_auth_policy(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/collect",
        json=payload(),
    )

    assert response.status_code == 503


def test_collect_endpoint_rejects_unknown_request_fields(monkeypatch):
    enable_dev_auth(monkeypatch)
    body = payload()
    body["new_farmer_questionnaire"] = True

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/collect",
        json=body,
    )

    assert response.status_code == 422

def test_collect_endpoint_accepts_existing_planting_date_field(monkeypatch):
    enable_dev_auth(monkeypatch)
    calls = []

    def fake_collect(farm, assessment_date, forecast_days):
        calls.append(farm)
        return {
            "farm_id": farm["farm_id"],
            "farm_context": {
                "planting_date_iso": farm.get("planting_date_iso"),
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(api, "collect_farm_evidence", fake_collect)
    body = payload()
    body["farm"]["planting_date_iso"] = "2026-12-01"

    response = TestClient(api.app).post(
        "/v1/agronomy/farm-evidence/collect",
        json=body,
    )

    assert response.status_code == 200
    assert calls[0]["planting_date_iso"] == "2026-12-01"
    assert response.json()["data"]["farm_context"]["planting_date_iso"] == "2026-12-01"
