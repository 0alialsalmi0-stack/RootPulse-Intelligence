from fastapi.testclient import TestClient

import pytest
import api


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def configure_test_auth(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def _record(parameter, unit, lower, upper, source_id, context, evidence_class="MEASURED"):
    return {
        "parameter": parameter,
        "unit": unit,
        "lower": lower,
        "upper": upper,
        "source_id": source_id,
        "evidence_class": evidence_class,
        "context": context,
    }


def _context():
    return {
        "farm_id": "farm-01",
        "crop_code": "TOMATO",
        "growth_stage_code": "MID_SEASON",
        "valid_date": "2026-12-10",
        "soil_layer_top_cm": 0.0,
        "soil_layer_bottom_cm": 100.0,
    }


def _complete_evidence():
    c = _context()
    weather = {"farm_id": c["farm_id"], "valid_date": c["valid_date"]}
    crop = {
        "farm_id": c["farm_id"],
        "crop_code": c["crop_code"],
        "growth_stage_code": c["growth_stage_code"],
    }
    soil = {
        "farm_id": c["farm_id"],
        "soil_layer_top_cm": c["soil_layer_top_cm"],
        "soil_layer_bottom_cm": c["soil_layer_bottom_cm"],
    }
    root = {**crop, "soil_layer_top_cm": c["soil_layer_top_cm"],
            "soil_layer_bottom_cm": c["soil_layer_bottom_cm"]}
    daily = weather
    values = [
        ("et0_mm_day", "mm/day", 5.0, 5.0, "weather-01", weather),
        ("kc", "dimensionless", 1.0, 1.0, "crop-ref-01", crop),
        ("p_at_et0_5", "dimensionless", 0.5, 0.5, "fao56-01", crop),
        ("field_capacity", "m3/m3", 0.30, 0.30, "soil-lab-fc", soil),
        ("wilting_point", "m3/m3", 0.15, 0.15, "soil-lab-wp", soil),
        ("effective_root_depth_m", "m", 0.8, 0.8, "root-profile-01", root),
        ("effective_soil_depth_m", "m", 1.0, 1.0, "soil-profile-01", soil),
        ("previous_depletion_mm", "mm", 65.0, 65.0, "balance-01", daily),
        ("effective_rainfall_mm", "mm", 0.0, 0.0, "rain-balance-01", daily),
        ("net_irrigation_applied_mm", "mm", 0.0, 0.0, "irrigation-log-01", daily),
    ]
    return [
        _record(*item, evidence_class="MEASURED")
        for item in values
    ]


def test_evidence_sensitivity_endpoint_fuses_all_inputs_and_returns_non_operational_grid(monkeypatch):
    response = client.post(
        "/v1/agronomy/evidence/sensitivity",
        json={**_context(), "evidence_records": _complete_evidence()},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assessment_status"] == "SENSITIVITY_ASSESSED_NON_OPERATIONAL"
    assert body["sensitivity"]["scenario_count"] == 1
    assert body["operational_recommendation_allowed"] is False
    assert body["instruction"] is None
    assert body["sensitivity"]["irrigation_volume_m3"] is None


def test_evidence_sensitivity_endpoint_blocks_context_mismatch(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    records = _complete_evidence()
    records[3]["context"]["soil_layer_bottom_cm"] = 30.0

    response = client.post(
        "/v1/agronomy/evidence/sensitivity",
        json={**_context(), "evidence_records": records},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assessment_status"] == "EVIDENCE_INCOMPLETE"
    assert "field_capacity" in body["missing_parameters"]
    assert body["sensitivity"] is None
    assert body["operational_recommendation_allowed"] is False


def test_evidence_sensitivity_endpoint_blocks_disjoint_measured_ranges(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    records = _complete_evidence()
    records.extend([
        _record(
            "field_capacity", "m3/m3", 0.45, 0.50,
            "conflicting-lab-report", {
                "farm_id": "farm-01",
                "soil_layer_top_cm": 0.0,
                "soil_layer_bottom_cm": 100.0,
            },
        ),
    ])

    response = client.post(
        "/v1/agronomy/evidence/sensitivity",
        json={**_context(), "evidence_records": records},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assessment_status"] == "BLOCKED_BY_CONFLICTED_EVIDENCE"
    assert body["evidence_fusion"]["conflicted_parameters"] == ["field_capacity"]
    assert body["sensitivity"] is None
    assert body["operational_recommendation_allowed"] is False


def test_evidence_sensitivity_endpoint_rejects_invalid_soil_layer(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    context = _context()
    context["soil_layer_bottom_cm"] = 0.0

    response = client.post(
        "/v1/agronomy/evidence/sensitivity",
        json={**context, "evidence_records": _complete_evidence()},
    )

    assert response.status_code == 422
