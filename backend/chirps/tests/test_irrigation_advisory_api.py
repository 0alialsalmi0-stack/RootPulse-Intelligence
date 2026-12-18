from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import api
from irrigation_advisory import create_evidence_attestation


SECRET = "rootpulse-api-test-signing-secret-32-bytes"


def advisory_payload():
    payload = {
        "crop_code": "TOMATO",
        "cultivar": "local-test-cultivar",
        "growth_stage_code": "MID_SEASON",
        "management_scenario_id": "fresh_market",
        "management_context": {"crop_height_m": 0.6},
        "et0_mm_day": 5.0,
        "kc": 1.0,
        "p_at_et0_5": 0.5,
        "field_capacity": 0.30,
        "wilting_point": 0.15,
        "effective_root_depth_m": 0.8,
        "effective_soil_depth_m": 1.0,
        "field_area_ha": 1.0,
        "previous_depletion_mm": 55.0,
        "effective_rainfall_mm": 0.0,
        "net_irrigation_applied_mm": 0.0,
        "application_efficiency": 0.85,
        "infiltration_rate_mm_hour": 20.0,
        "application_rate_mm_hour": 10.0,
        "total_flow_rate_m3_hour": 10.0,
        "freshness": "FRESH",
        "evidence_quality": {
            "et0": "LOCALLY_VALIDATED",
            "kc": "LOCALLY_VALIDATED",
            "p": "FAO_REFERENCE_REVIEWED",
            "soil_water": "LAB_MEASURED",
            "root_depth": "FIELD_MEASURED",
            "initial_depletion": "CONTINUOUS_BALANCE_TRACKED",
            "effective_rainfall": "MEASURED_EFFECTIVE",
            "field_area": "SURVEYED",
            "application_efficiency": "FIELD_MEASURED",
            "infiltration_rate": "FIELD_MEASURED",
            "application_rate": "FIELD_MEASURED",
            "flow_rate": "FIELD_MEASURED",
            "salinity": "ASSESSED",
            "drainage": "ADEQUATE_ASSESSED",
        },
        "source_ids": {
            "et0": "farm_weather_station_01_validation_001",
            "crop_coefficient": "local_extension_validation_2026",
            "depletion_fraction": "FAO56_REV1_2025_TABLE_8_1",
            "soil": "soil_lab_report_001",
            "root_depth": "field_profile_001",
            "initial_depletion": "soil_moisture_log_001",
            "effective_rainfall": "rain_gauge_runoff_balance_001",
            "field_area": "survey_001",
            "irrigation_system": "flow_test_001",
            "salinity": "water_soil_lab_001",
            "drainage": "field_drainage_assessment_001",
            "flow_rate": "flow_test_001",
        },
    }
    now = datetime.now(timezone.utc)
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-api-test",
        issued_at_utc=now.isoformat(),
        expires_at_utc=(now + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    return payload


def test_daily_advisory_api_returns_instruction_only_with_validated_and_signed_evidence(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", SECRET)
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_APPROVED_ISSUERS", "authorized-agronomist-api-test")
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = TestClient(api.app).post(
        "/v1/agronomy/irrigation-advisory/daily",
        json=advisory_payload(),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["operational_recommendation_allowed"] is True
    assert data["recommendation_status"] == "IRRIGATION_REQUIRED"
    assert data["irrigation"]["runtime_hours"] is not None


def test_daily_advisory_api_blocks_forecast_et0(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", SECRET)
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = advisory_payload()
    payload["evidence_quality"]["et0"] = "ESTIMATED"
    response = TestClient(api.app).post(
        "/v1/agronomy/irrigation-advisory/daily",
        json=payload,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["operational_recommendation_allowed"] is False
    assert data["recommendation_status"] == "BLOCKED_BY_EVIDENCE"
    assert data["quantitative_irrigation_outputs_released"] is False
    assert data["root_zone"]["recommended_refill_mm"] is None
    assert data["root_zone"]["irrigation_triggered"] is None
    assert data["irrigation"]["net_refill_depth_mm"] is None
    assert data["irrigation"]["gross_application_depth_mm"] is None
    assert data["irrigation"]["net_volume_m3"] is None
    assert data["irrigation"]["gross_volume_m3"] is None
    assert data["irrigation"]["runtime_hours"] is None


def test_daily_advisory_api_rejects_root_depth_beyond_soil_depth(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", SECRET)
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = advisory_payload()
    payload["effective_root_depth_m"] = 1.5
    response = TestClient(api.app).post(
        "/v1/agronomy/irrigation-advisory/daily",
        json=payload,
    )
    assert response.status_code == 422


def test_daily_advisory_api_rejects_unexpected_fields(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", SECRET)
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = advisory_payload()
    payload["guess_efficiency"] = 0.9
    response = TestClient(api.app).post(
        "/v1/agronomy/irrigation-advisory/daily",
        json=payload,
    )
    assert response.status_code == 422


def test_crop_reference_catalog_endpoint_returns_versioned_fao_data(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = TestClient(api.app).get("/v1/reference/crops")
    assert response.status_code == 200
    data = response.json()
    assert data["catalog_id"] == "ROOTPULSE_FAO56_REV1_2025_REFERENCE"
    assert data["operational_use_allowed"] is False
    assert any(crop["code"] == "DATE_PALM" for crop in data["crops"])


def fao56_et0_payload(observed_at=None, local_validation_id=""):
    from datetime import datetime, timezone, timedelta

    observed = (
        datetime.fromisoformat(observed_at)
        if observed_at
        else datetime.now(timezone.utc)
    )
    local_observation = observed.astimezone(timezone.utc) + timedelta(minutes=180)
    return {
        "tmax_c": 30.0,
        "tmin_c": 20.0,
        "rhmax_percent": 90.0,
        "rhmin_percent": 40.0,
        "wind_speed_2m_m_s": 2.0,
        "solar_radiation_mj_m2_day": 20.0,
        "elevation_m": 50.0,
        "latitude_deg": 15.3,
        "day_of_year": local_observation.timetuple().tm_yday,
        "station_utc_offset_minutes": 180,
        "source_id": "hadramout_station_01",
        "observed_at_utc": observed.astimezone(timezone.utc).isoformat(),
        "weather_input_quality": "FIELD_MEASURED",
        "local_validation_id": local_validation_id,
    }

def test_fao56_et0_api_marks_unvalidated_station_calculation_non_operational(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = fao56_et0_payload()
    response = TestClient(api.app).post("/v1/weather/et0/fao56", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["data"]["et0_mm_day"] > 0
    assert data["provenance"]["et0_quality"] == "CALCULATED_FROM_MEASURED_WEATHER"
    assert data["provenance"]["eligible_for_advisory_quality_gate"] is False
    assert data["operational_recommendation_allowed"] is False


def test_fao56_et0_api_requires_local_validation_for_advisory_eligibility(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = fao56_et0_payload(local_validation_id="ET0-CAL-2026-001")
    response = TestClient(api.app).post("/v1/weather/et0/fao56", json=payload)
    assert response.status_code == 200
    assert response.json()["provenance"]["et0_quality"] == "LOCALLY_VALIDATED"
    assert response.json()["provenance"]["eligible_for_advisory_quality_gate"] is True
    assert response.json()["operational_recommendation_allowed"] is False


def test_fao56_et0_api_marks_old_observations_stale(monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    payload = fao56_et0_payload(observed_at=old, local_validation_id="ET0-CAL-2026-001")
    response = TestClient(api.app).post("/v1/weather/et0/fao56", json=payload)
    assert response.status_code == 200
    assert response.json()["provenance"]["freshness"] == "STALE"
    assert response.json()["provenance"]["eligible_for_advisory_quality_gate"] is False


def test_fao56_et0_api_rejects_estimated_weather_claiming_local_measurement_validation(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    payload = fao56_et0_payload(local_validation_id="ET0-CAL-2026-001")
    payload["weather_input_quality"] = "ESTIMATED"
    response = TestClient(api.app).post("/v1/weather/et0/fao56", json=payload)
    assert response.status_code == 422
