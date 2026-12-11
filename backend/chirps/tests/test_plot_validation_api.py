import pytest
from fastapi.testclient import TestClient

import api


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def allow_local_dev(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")

POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [49.1, 15.2],
        [49.11, 15.2],
        [49.11, 15.21],
        [49.1, 15.21],
        [49.1, 15.2],
    ]],
}


def valid_payload():
    return {
        "farm_id": "farm-1",
        "plot_id": "plot-1",
        "name": "North plot",
        "geometry": POLYGON,
        "area_hectares": 0.75,
        "crop_code": "TOMATO",
        "cultivar": "local",
        "planting_date": "2026-10-01",
        "crop_stage_code": "MID_SEASON",
    }


def test_plot_validation_endpoint_checks_geometry_without_persisting():
    response = client.post("/v1/plots/validate", json=valid_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["validation_status"] == "VALIDATED_GEOMETRY_AND_INPUT_SHAPE"
    assert body["geometry"]["geometry_valid"] is True
    assert body["area_source"] == "USER_PROVIDED_NOT_GEODESICALLY_VERIFIED"
    assert body["persistence"] == "NOT_STORED"
    assert body["operational_recommendation_allowed"] is False


def test_plot_validation_rejects_self_intersecting_polygon():
    payload = valid_payload()
    payload["geometry"] = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 15.2], [49.11, 15.21], [49.1, 15.21],
            [49.11, 15.2], [49.1, 15.2],
        ]],
    }
    response = client.post("/v1/plots/validate", json=payload)
    assert response.status_code == 422


def test_plot_validation_rejects_unpaired_soil_values():
    payload = valid_payload()
    payload["field_capacity"] = 0.3
    response = client.post("/v1/plots/validate", json=payload)
    assert response.status_code == 422


def test_plot_validation_keeps_user_soil_values_unverified():
    payload = valid_payload()
    payload.update({
        "field_capacity": 0.3,
        "wilting_point": 0.15,
        "soil_parameter_source": "User-supplied lab report; pending review",
        "soil_parameter_quality": "USER_ENTERED_UNVERIFIED",
    })
    response = client.post("/v1/plots/validate", json=payload)
    assert response.status_code == 200
    assert response.json()["soil_parameter_quality"] == "USER_ENTERED_UNVERIFIED"
