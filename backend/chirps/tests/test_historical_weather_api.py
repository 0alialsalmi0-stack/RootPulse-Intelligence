from datetime import date

import pytest
from fastapi.testclient import TestClient

import api


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def configure_test_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_historical_weather_endpoint_returns_model_evidence_without_operational_release(monkeypatch):
    def fake_fetch(latitude, longitude, start_date, end_date):
        assert latitude == pytest.approx(15.3)
        assert longitude == pytest.approx(49.1)
        assert start_date == date(2026, 11, 30)
        assert end_date == date(2026, 12, 1)
        return {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "MODEL_ESTIMATE",
            "records": [{"date": "2026-11-30", "et0_fao_evapotranspiration": 4.5}],
            "raw_precipitation_is_effective_rainfall": False,
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(api, "fetch_historical_weather", fake_fetch)
    response = client.post(
        "/v1/weather/historical",
        json={
            "latitude": 15.3,
            "longitude": 49.1,
            "start_date": "2026-11-30",
            "end_date": "2026-12-01",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["evidence_class"] == "MODEL_ESTIMATE"
    assert body["data"]["raw_precipitation_is_effective_rainfall"] is False
    assert body["data"]["operational_recommendation_allowed"] is False


def test_historical_weather_endpoint_rejects_invalid_interval():
    response = client.post(
        "/v1/weather/historical",
        json={
            "latitude": 15.3,
            "longitude": 49.1,
            "start_date": "2026-12-02",
            "end_date": "2026-12-01",
        },
    )
    assert response.status_code == 422
