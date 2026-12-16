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


def _product(source_id, model_id, dataset, et0):
    return {
        "source_id": source_id,
        "model_id": model_id,
        "dataset": dataset,
        "evidence_class": "MODEL_ESTIMATE",
        "requested_latitude": 15.3,
        "requested_longitude": 49.1,
        "timezone": "Asia/Aden",
        "units": {
            "et0_fao_evapotranspiration": "mm/day",
            "precipitation_sum": "mm/day",
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
            "relative_humidity_2m_mean": "%",
            "relative_humidity_2m_max": "%",
            "relative_humidity_2m_min": "%",
            "wind_speed_10m_mean": "m/s",
            "wind_speed_10m_max": "m/s",
            "shortwave_radiation_sum": "MJ/m²/day",
        },
        "records": [
            {
                "date": "2026-11-30",
                "et0_fao_evapotranspiration": et0,
                "precipitation_sum": 1.0,
                "temperature_2m_max": 31.0,
                "temperature_2m_min": 20.0,
                "relative_humidity_2m_mean": 50.0,
                "relative_humidity_2m_max": 80.0,
                "relative_humidity_2m_min": 30.0,
                "wind_speed_10m_mean": 3.0,
                "wind_speed_10m_max": 6.0,
                "shortwave_radiation_sum": 22.0,
            }
        ],
    }


def test_weather_model_comparison_endpoint_returns_non_operational_difference_report(monkeypatch):
    def fake_forecast(latitude, longitude, start_date, end_date):
        assert start_date == date(2026, 11, 30)
        assert end_date == date(2026, 11, 30)
        return _product(
            "open_meteo_ecmwf_ifs_historical_forecast",
            "ecmwf_ifs",
            "Historical Forecast API",
            5.0,
        )

    def fake_reanalysis(latitude, longitude, start_date, end_date):
        return _product(
            "open_meteo_era5_seamless_reanalysis",
            "era5_seamless",
            "Historical Weather API",
            4.0,
        )

    monkeypatch.setattr(api, "fetch_historical_forecast", fake_forecast)
    monkeypatch.setattr(api, "fetch_historical_weather", fake_reanalysis)
    response = client.post(
        "/v1/weather/model-comparison",
        json={
            "latitude": 15.3,
            "longitude": 49.1,
            "start_date": "2026-11-30",
            "end_date": "2026-11-30",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["comparison"]["comparison_type"] == (
        "MODEL_TO_MODEL_DISAGREEMENT_NOT_VALIDATION"
    )
    assert body["data"]["comparison"]["summary"]["et0_fao_evapotranspiration"][
        "mean_signed_difference"
    ] == 1.0
    assert body["operational_recommendation_allowed"] is False


def test_weather_model_comparison_endpoint_rejects_dates_before_model_archive():
    response = client.post(
        "/v1/weather/model-comparison",
        json={
            "latitude": 15.3,
            "longitude": 49.1,
            "start_date": "2022-11-06",
            "end_date": "2022-11-07",
        },
    )
    assert response.status_code == 422


def test_weather_model_comparison_endpoint_rejects_overlong_period():
    response = client.post(
        "/v1/weather/model-comparison",
        json={
            "latitude": 15.3,
            "longitude": 49.1,
            "start_date": "2026-10-01",
            "end_date": "2026-11-01",
        },
    )
    assert response.status_code == 422
