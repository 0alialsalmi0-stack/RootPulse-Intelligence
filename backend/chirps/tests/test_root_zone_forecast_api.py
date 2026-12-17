from fastapi.testclient import TestClient

import api


def enable_dev_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def range_item(low, high=None, source="source"):
    return {
        "min": low,
        "max": low if high is None else high,
        "source_ids": [source],
    }


def request_payload():
    return {
        "farm_id": "farm-forecast-01",
        "crop_code": "TOMATO",
        "timezone": "Asia/Aden",
        "start_date": "2026-12-17",
        "parameter_ranges": {
            "field_capacity": range_item(0.30, source="soilgrids_fc"),
            "wilting_point": range_item(0.15, source="soilgrids_wp"),
            "effective_root_depth_m": range_item(0.8, source="fao_root_depth"),
            "effective_soil_depth_m": range_item(1.0, source="soil_profile"),
            "p_at_et0_5": range_item(0.5, source="fao56_p"),
            "kc": range_item(1.0, source="fao56_kc"),
            "initial_depletion_mm": range_item(55.0, source="model_spinup_range"),
        },
        "daily_forcing": [
            {
                "date": "2026-12-17",
                "et0_mm_day": range_item(5.0, source="open_meteo_forecast"),
                "effective_rainfall_mm": range_item(0.0, source="effective_rain_model"),
                "net_irrigation_applied_mm": range_item(0.0, source="operation_log"),
            },
            {
                "date": "2026-12-18",
                "et0_mm_day": range_item(5.5, source="open_meteo_forecast"),
                "effective_rainfall_mm": range_item(0.0, source="effective_rain_model"),
                "net_irrigation_applied_mm": range_item(0.0, source="operation_log"),
            },
        ],
    }


def test_root_zone_forecast_api_returns_daily_non_operational_envelope(monkeypatch):
    enable_dev_auth(monkeypatch)
    response = TestClient(api.app).post(
        "/v1/agronomy/root-zone/forecast",
        json=request_payload(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["model"] == "ROOTPULSE_FAO56_BOUNDED_DAILY_ROOT_ZONE_FORECAST_V1"
    assert body["data"]["forecast_day_count"] == 2
    assert body["data"]["daily_forecast"][0]["status"] == (
        "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE"
    )
    assert body["data"]["operational_irrigation_instruction_allowed"] is False
    assert body["data"]["irrigation_depth_mm"] is None
    assert "not a probability" in body["scientific_note"]


def test_root_zone_forecast_api_rejects_missing_provenance(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = request_payload()
    payload["parameter_ranges"]["kc"]["source_ids"] = []

    response = TestClient(api.app).post(
        "/v1/agronomy/root-zone/forecast",
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "invalid_root_zone_forecast"


def test_root_zone_forecast_api_rejects_nonconsecutive_dates(monkeypatch):
    enable_dev_auth(monkeypatch)
    payload = request_payload()
    payload["daily_forcing"][1]["date"] = "2026-12-19"

    response = TestClient(api.app).post(
        "/v1/agronomy/root-zone/forecast",
        json=payload,
    )

    assert response.status_code == 422
