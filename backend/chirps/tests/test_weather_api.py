import pytest
from fastapi.testclient import TestClient

import api


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def allow_local_dev_for_file(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_weather_forecast_endpoint_returns_cache_and_provenance(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)

    def fake_forecast(latitude, longitude, forecast_days):
        assert latitude == 15.3
        assert longitude == 49.1
        assert forecast_days == 3
        return {
            "source_id": "open_meteo_forecast",
            "et0_quality": "ESTIMATED",
            "freshness": "STALE",
            "cache_status": "STALE_CACHE",
            "operational_recommendation_allowed": False,
            "records": [],
        }

    monkeypatch.setattr(api, "get_forecast", fake_forecast)
    response = client.post(
        "/v1/weather/forecast",
        json={"latitude": 15.3, "longitude": 49.1, "forecast_days": 3},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["freshness"] == "STALE"
    assert data["et0_quality"] == "ESTIMATED"
    assert data["operational_recommendation_allowed"] is False


def test_monthly_effective_rainfall_endpoint_is_explicitly_estimated(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    response = client.post(
        "/v1/agronomy/effective-rainfall/monthly",
        json={
            "raw_precipitation_mm": 90,
            "slope_percent": 2,
            "method": "FAO_AGLW_MONTHLY",
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["effective_rainfall_mm"] == 47
    assert data["temporal_resolution"] == "monthly"
    assert data["operational_recommendation_allowed"] is False


def test_effective_rainfall_endpoint_rejects_steep_slope():
    response = client.post(
        "/v1/agronomy/effective-rainfall/monthly",
        json={
            "raw_precipitation_mm": 90,
            "slope_percent": 5.5,
        },
    )
    assert response.status_code == 422
