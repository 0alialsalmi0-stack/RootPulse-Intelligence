from fastapi.testclient import TestClient

import api


def enable_dev_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def payload():
    return {
        "crop_code": "TOMATO",
        "region_code": "YE-HU",
        "weather": {
            "source_id": "open_meteo_forecast",
            "evidence_class": "FORECAST",
            "timezone": "Asia/Aden",
            "units": {"temperature_2m_max": "°C"},
            "records": [
                {"date": "2026-06-01", "temperature_2m_max": 39},
                {"date": "2026-06-02", "temperature_2m_max": 40},
            ],
        },
        "threshold_rules": [{
            "rule_id": "tomato-heat-watch",
            "hazard_type": "HEAT_STRESS_SCREEN",
            "variable": "temperature_2m_max",
            "operator": "gte",
            "threshold": 38,
            "unit": "°C",
            "severity": "WATCH",
            "minimum_consecutive_days": 2,
            "source": {
                "source_id": "reviewed_crop_reference",
                "citation": "Published crop-specific threshold reference",
            },
            "applicability": {
                "crop_codes": ["TOMATO"],
                "region_code": "YE-HU",
            },
        }],
    }


def test_weather_hazard_endpoint_returns_traceable_screening_not_operational_warning(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/weather-hazards/assess",
        json=payload(),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["operational_recommendation_allowed"] is False
    assert body["data"]["status"] == "ALERTS_FOUND"
    alert = body["data"]["alerts"][0]
    assert alert["threshold_source"]["source_id"] == "reviewed_crop_reference"
    assert alert["weather_evidence_class"] == "FORECAST"
    assert body["data"]["hazards_not_assessed"]["flash_flood"]["status"] == "NOT_ASSESSED"


def test_weather_hazard_endpoint_rejects_missing_threshold_citation(monkeypatch):
    enable_dev_auth(monkeypatch)
    data = payload()
    data["threshold_rules"][0]["source"] = {"source_id": "reference-without-citation"}
    response = TestClient(api.app).post(
        "/v1/agronomy/weather-hazards/assess",
        json=data,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "invalid_weather_hazard_assessment"


def test_weather_hazard_endpoint_requires_authentication(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)
    response = TestClient(api.app).post(
        "/v1/agronomy/weather-hazards/assess",
        json=payload(),
    )
    assert response.status_code == 503
