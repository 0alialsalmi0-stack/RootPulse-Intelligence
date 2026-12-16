from fastapi.testclient import TestClient

import api


def test_soil_reference_endpoint_is_reference_only(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = TestClient(api.app).get("/v1/reference/soil")
    assert response.status_code == 200
    data = response.json()
    assert data["catalog_id"] == "ROOTPULSE_HADRAMOUT_SOIL_REFERENCE"
    assert data["operational_use_allowed"] is False


def test_irrigation_reference_endpoint_keeps_historical_intervals_non_operational(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = TestClient(api.app).get("/v1/reference/irrigation")
    assert response.status_code == 200
    data = response.json()
    assert data["catalog_id"] == "ROOTPULSE_HADRAMOUT_IRRIGATION_REFERENCE"
    assert data["operational_use_allowed"] is False
    assert all(
        item["evidence_status"] == "HISTORICAL_DOCUMENTED_PRACTICE_NOT_A_RECOMMENDATION"
        for item in data["historical_observed_intervals"]
    )
