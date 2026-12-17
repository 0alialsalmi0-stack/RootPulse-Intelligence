import pytest
from fastapi.testclient import TestClient

import api
from wapor_v3_client import WaPORUnavailableError


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def allow_test_api(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def test_wapor_mapset_endpoint_returns_public_catalogue(monkeypatch):
    monkeypatch.setattr(
        "api.WaPORV3Client.list_mapsets",
        lambda self: [{"code": "L1-RSM-D", "caption": "Relative soil moisture"}],
    )

    response = client.get("/v1/earth-observation/wapor/mapsets")

    assert response.status_code == 200
    body = response.json()
    assert body["authentication_required_by_provider"] is False
    assert body["mapsets"][0]["code"] == "L1-RSM-D"


def test_wapor_summary_endpoint_preserves_remote_sensing_evidence(monkeypatch):
    expected = {
        "provider": "FAO",
        "dataset": "WaPOR v3",
        "mapset_code": "L1-RSM-D",
        "raster_code": "WAPOR-3.L1-RSM-D.2026-12-D1",
        "unit": "%",
        "statistics": {"mean": 42.0},
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "not_field_measurement": True,
        "not_direct_root_zone_measurement": True,
    }
    monkeypatch.setattr(
        "api.WaPORV3Client.summarize_polygon",
        lambda self, mapset, geometry, raster: expected,
    )

    response = client.post(
        "/v1/earth-observation/wapor/summary",
        json={
            "mapset_code": "L1-RSM-D",
            "raster_code": "WAPOR-3.L1-RSM-D.2026-12-D1",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[49, 15], [49.01, 15], [49.01, 15.01], [49, 15.01], [49, 15]]],
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["result"]["evidence_class"] == "REMOTE_SENSING_ESTIMATE"
    assert body["result"]["not_direct_root_zone_measurement"] is True
    assert response.headers.get("x-request-id")


def test_wapor_summary_maps_missing_data_to_service_unavailable(monkeypatch):
    def unavailable(*args, **kwargs):
        raise WaPORUnavailableError("no raster")

    monkeypatch.setattr("api.WaPORV3Client.summarize_polygon", unavailable)

    response = client.post(
        "/v1/earth-observation/wapor/summary",
        json={
            "mapset_code": "L1-RSM-D",
            "raster_code": "WAPOR-3.L1-RSM-D.2026-12-D1",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[49, 15], [49.01, 15], [49.01, 15.01], [49, 15.01], [49, 15]]],
            },
        },
    )

    assert response.status_code == 503


def test_wapor_summary_rejects_unrecognized_mapset_code():
    response = client.post(
        "/v1/earth-observation/wapor/summary",
        json={
            "mapset_code": "L9-SECRET-D",
            "raster_code": "WAPOR-3.L9-SECRET-D.2026-12-D1",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[49, 15], [49.01, 15], [49.01, 15.01], [49, 15.01], [49, 15]]],
            },
        },
    )

    assert response.status_code == 422



def test_wapor_summary_requires_explicit_dated_raster_code():
    response = client.post(
        "/v1/earth-observation/wapor/summary",
        json={
            "mapset_code": "L1-RSM-D",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[49, 15], [49.01, 15], [49.01, 15.01], [49, 15.01], [49, 15]]],
            },
        },
    )

    assert response.status_code == 422
