from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

import api
import farm_evidence_pipeline as evidence_pipeline


client = TestClient(api.app)


@pytest.fixture(autouse=True)
def reset_environment(monkeypatch):
    monkeypatch.delenv(
        "ROOTPULSE_API_TOKEN",
        raising=False,
    )
    monkeypatch.delenv(
        "APP_ENV",
        raising=False,
    )
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")


def make_payload(**overrides):
    payload = {
        "longitude": 49.124,
        "latitude": 14.543,
        "start_date": "2025-11-01",
        "end_date": "2025-11-03",
    }
    payload.update(overrides)
    return payload


def test_health_check_does_not_call_provider():
    response = client.get("/healthz")

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "ok"
    assert body["service"] == "rootpulse-rainfall-api"
    assert body["authentication_configured"] is False
    assert body["effective_rainfall_calculated"] is False
    assert body["provider_cache"]["configured_backend"] in {"memory", "postgresql"}
    assert isinstance(body["provider_cache"]["shared_across_instances"], bool)
    assert response.headers.get("x-request-id")
    assert response.headers["cache-control"] == "no-store"


def test_readyz_reports_missing_farmer_database_without_disclosing_dsn(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)

    response = client.get("/readyz")

    assert response.status_code == 503
    readiness = response.json()["detail"]["readiness"]
    assert readiness == {
        "ready": False,
        "configured": False,
        "reachable": False,
        "schema_ready": False,
        "status": "NOT_CONFIGURED",
        "migration_version": None,
    }


def test_readyz_reports_ready_when_farmer_database_is_verified(monkeypatch):
    monkeypatch.setattr(
        api,
        "farmer_database_readiness",
        lambda: {
            "ready": True,
            "configured": True,
            "reachable": True,
            "schema_ready": True,
            "status": "READY",
            "migration_version": "2026_12_24_001",
        },
    )

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["checks"]["farmer_database"]["migration_version"] == "2026_12_24_001"


def test_production_without_token_disables_protected_endpoints(
    monkeypatch,
):
    monkeypatch.setenv("APP_ENV", "production")

    response = client.get("/v1/providers")

    assert response.status_code == 503


def test_authentication_rejects_missing_and_invalid_tokens(
    monkeypatch,
):
    monkeypatch.setenv(
        "ROOTPULSE_API_TOKEN",
        "test-secret",
    )

    missing = client.get("/v1/providers")

    wrong = client.get(
        "/v1/providers",
        headers={
            "Authorization": "Bearer wrong-secret",
        },
    )

    valid = client.get(
        "/v1/providers",
        headers={
            "Authorization": "Bearer test-secret",
        },
    )

    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert valid.status_code == 200


def test_provider_catalog_keeps_sources_separate():
    response = client.get("/v1/providers")

    assert response.status_code == 200

    body = response.json()
    providers = body["providers"]

    assert providers[0]["id"] == "climateserv_chirps"
    assert "v2.0" in providers[0]["lineage"]
    assert providers[0]["substitution_allowed"] is False

    assert providers[1]["id"] == "open_meteo_archive"
    assert providers[1]["substitution_allowed"] is False

    ecmwf = next(
        item for item in providers
        if item["id"] == "open_meteo_ecmwf_ifs_historical_forecast"
    )
    assert ecmwf["evidence_class"] == "MODEL_ESTIMATE"
    assert ecmwf["not_field_measurement"] is True
    assert ecmwf["substitution_allowed"] is False

    era5 = next(item for item in providers if item["id"] == "open_meteo_era5_seamless_reanalysis")
    assert era5["evidence_class"] == "MODEL_ESTIMATE"
    assert era5["not_field_measurement"] is True
    assert era5["substitution_allowed"] is False

    assert body["policy"]["cross_provider_merge"] is False
    assert body["policy"]["effective_rainfall"] == "not_calculated"


def test_climateserv_endpoint_uses_existing_client_and_preserves_null(
    monkeypatch,
):
    class FakeConfig:
        def __init__(self, max_wait_seconds):
            assert max_wait_seconds == 75

    class FakeClient:
        def __init__(self, config):
            assert isinstance(config, FakeConfig)

        def fetch_daily_point(
            self,
            longitude,
            latitude,
            start_date,
            end_date,
        ):
            assert longitude == pytest.approx(49.124)
            assert latitude == pytest.approx(14.543)
            assert start_date == date(2025, 11, 1)
            assert end_date == date(2025, 11, 3)

            return {
                "provider": "ClimateSERV / SERVIR",
                "dataset": "UCSB CHIRPS daily rainfall",
                "dataset_version": (
                    "2.0 endpoint lineage; API response "
                    "does not expose version metadata"
                ),
                "records": [
                    {
                        "date": "2025-11-01",
                        "precipitation_mm": 0.0,
                    },
                    {
                        "date": "2025-11-02",
                        "precipitation_mm": None,
                    },
                    {
                        "date": "2025-11-03",
                        "precipitation_mm": 2.0,
                    },
                ],
            }

    monkeypatch.setattr(api, "ClimateServConfig", FakeConfig)
    monkeypatch.setattr(api, "ClimateServClient", FakeClient)

    response = client.post(
        "/v1/rainfall/climateserv",
        json=make_payload(),
    )

    assert response.status_code == 200

    body = response.json()

    assert body["source_id"] == "climateserv_chirps"
    assert body["data"]["records"][0]["precipitation_mm"] == 0.0
    assert body["data"]["records"][1]["precipitation_mm"] is None
    assert body["effective_rainfall_mm"] is None
    assert body["request_id"]


def test_open_meteo_endpoint_keeps_its_own_source_identity(
    monkeypatch,
):
    def fake_fetch(
        longitude,
        latitude,
        start_date,
        end_date,
    ):
        return {
            "provider": "Open-Meteo",
            "dataset": "Historical Weather API precipitation_sum",
            "records": [
                {
                    "date": "2025-11-01",
                    "precipitation_mm": 1.2,
                    "unit": "mm/day",
                    "is_missing": False,
                },
            ],
            "provenance_note": "This is not CHIRPS.",
        }

    monkeypatch.setattr(
        api,
        "fetch_daily_rainfall",
        fake_fetch,
    )

    response = client.post(
        "/v1/rainfall/open-meteo",
        json=make_payload(
            start_date="2025-11-01",
            end_date="2025-11-01",
        ),
    )

    assert response.status_code == 200

    body = response.json()

    assert body["source_id"] == "open_meteo_archive"
    assert body["data"]["provider"] == "Open-Meteo"
    assert body["effective_rainfall_mm"] is None
    assert "not CHIRPS" in body["data"]["provenance_note"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"longitude": 181},
        {"longitude": -181},
        {"latitude": 91},
        {"latitude": -91},
        {"end_date": "2025-10-31"},
        {"end_date": "2025-12-10"},
        {"unexpected_field": "not-allowed"},
    ],
)
def test_invalid_request_is_rejected(overrides):
    response = client.post(
        "/v1/rainfall/open-meteo",
        json=make_payload(**overrides),
    )

    assert response.status_code == 422


def test_nan_coordinate_is_rejected():
    with pytest.raises(Exception):
        api.RainfallRequest(
            longitude=float("nan"),
            latitude=14.543,
            start_date=date(2025, 11, 1),
            end_date=date(2025, 11, 1),
        )


def test_climateserv_timeout_returns_504(monkeypatch):
    class FakeClient:
        def __init__(self, config):
            pass

        def fetch_daily_point(self, *args):
            raise api.ClimateServError(
                "ClimateSERV job timed out."
            )

    monkeypatch.setattr(
        api,
        "ClimateServClient",
        FakeClient,
    )

    response = client.post(
        "/v1/rainfall/climateserv",
        json=make_payload(
            start_date="2025-11-01",
            end_date="2025-11-01",
        ),
    )

    assert response.status_code == 504
    assert (
        response.json()["detail"]["error"]
        == "upstream_timeout"
    )


def test_climateserv_provider_error_returns_502(monkeypatch):
    class FakeClient:
        def __init__(self, config):
            pass

        def fetch_daily_point(self, *args):
            raise api.ClimateServError(
                "Provider unavailable."
            )

    monkeypatch.setattr(
        api,
        "ClimateServClient",
        FakeClient,
    )

    response = client.post(
        "/v1/rainfall/climateserv",
        json=make_payload(
            start_date="2025-11-01",
            end_date="2025-11-01",
        ),
    )

    assert response.status_code == 502


def test_open_meteo_provider_error_returns_502(monkeypatch):
    def fake_fetch(*args):
        raise api.OpenMeteoError(
            "Open-Meteo unavailable."
        )

    monkeypatch.setattr(
        api,
        "fetch_daily_rainfall",
        fake_fetch,
    )

    response = client.post(
        "/v1/rainfall/open-meteo",
        json=make_payload(
            start_date="2025-11-01",
            end_date="2025-11-01",
        ),
    )

    assert response.status_code == 502


def test_raw_rainfall_is_never_returned_as_effective_rainfall(
    monkeypatch,
):
    monkeypatch.setattr(
        api,
        "fetch_daily_rainfall",
        lambda *args: {
            "provider": "Open-Meteo",
            "records": [],
        },
    )

    response = client.post(
        "/v1/rainfall/open-meteo",
        json=make_payload(
            start_date="2025-11-01",
            end_date="2025-11-01",
        ),
    )

    assert response.status_code == 200
    assert response.json()["effective_rainfall_mm"] is None


def test_copernicus_endpoint_returns_catalogue_metadata_only(monkeypatch):
    def fake_search(
        intersects,
        start_datetime,
        end_datetime,
        collection,
        limit,
        cloud_cover_max,
    ):
        assert intersects["type"] == "Polygon"
        assert collection == "sentinel-2-l2a"
        assert limit == 5
        assert cloud_cover_max == 15
        return {
            "provider": "Copernicus Data Space Ecosystem",
            "collection": collection,
            "returned_items": 1,
            "items": [{"item_id": "S2A_TEST"}],
            "scientific_limitations": [
                "This response is acquisition metadata, not processed imagery."
            ],
        }

    monkeypatch.setattr(api, "search_copernicus_items", fake_search)
    payload = {
        "intersects": {
            "type": "Polygon",
            "coordinates": [[
                [48.0, 14.0],
                [48.1, 14.0],
                [48.1, 14.1],
                [48.0, 14.1],
                [48.0, 14.0],
            ]],
        },
        "start_datetime": "2025-11-01T00:00:00Z",
        "end_datetime": "2025-11-30T23:59:59Z",
        "collection": "sentinel-2-l2a",
        "limit": 5,
        "cloud_cover_max": 15,
    }

    response = client.post(
        "/v1/earth-observation/search",
        json=payload,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_id"] == "copernicus_dataspace_stac"
    assert body["data"]["items"][0]["item_id"] == "S2A_TEST"
    assert "processed imagery" in body["data"]["scientific_limitations"][0]


def test_copernicus_endpoint_rejects_unsupported_collection():
    payload = {
        "intersects": {
            "type": "Polygon",
            "coordinates": [[
                [48.0, 14.0],
                [48.1, 14.0],
                [48.1, 14.1],
                [48.0, 14.1],
                [48.0, 14.0],
            ]],
        },
        "start_datetime": "2025-11-01T00:00:00Z",
        "end_datetime": "2025-11-30T23:59:59Z",
        "collection": "landsat-9",
    }

    response = client.post(
        "/v1/earth-observation/search",
        json=payload,
    )

    assert response.status_code == 422


def test_copernicus_endpoint_requires_authentication_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)

    response = client.post(
        "/v1/earth-observation/search",
        json={},
    )

    assert response.status_code == 503


def test_chirps_v3_endpoint_keeps_daily_disaggregation_lineage(monkeypatch):
    def fake_fetch(geometry, start_date, end_date, product):
        assert geometry["type"] == "Polygon"
        assert start_date == date(2025, 11, 1)
        assert end_date == date(2025, 11, 2)
        assert product == "sat"
        return {
            "provider": "Climate Hazards Center",
            "dataset": "CHIRPS v3 daily final",
            "dataset_version": "3.0",
            "product": "sat",
            "daily_disaggregation_source": "NASA IMERG Late V07",
            "record_count": 1,
            "records": [{"date": "2025-11-01", "precipitation_mean_mm": 2.0}],
            "methodological_notes": [
                "Daily values are pentad-constrained temporal disaggregations."
            ],
        }

    monkeypatch.setattr(api, "fetch_chirps_v3_geometry", fake_fetch)
    payload = {
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [48.0, 14.0],
                [48.1, 14.0],
                [48.1, 14.1],
                [48.0, 14.1],
                [48.0, 14.0],
            ]],
        },
        "start_date": "2025-11-01",
        "end_date": "2025-11-02",
        "product": "sat",
    }

    response = client.post("/v1/rainfall/chirps-v3", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["source_id"] == "chirps_v3_direct_cog"
    assert body["data"]["dataset_version"] == "3.0"
    assert body["data"]["daily_disaggregation_source"] == "NASA IMERG Late V07"
    assert body["effective_rainfall_mm"] is None
    assert "pentadal totals" in body["scientific_note"]


def test_chirps_v3_endpoint_rejects_extra_fields():
    response = client.post(
        "/v1/rainfall/chirps-v3",
        json={
            "geometry": {"type": "Point", "coordinates": [49.124, 14.543]},
            "start_date": "2025-11-01",
            "end_date": "2025-11-01",
            "product": "rnl",
            "provider_override": "do-not-allow",
        },
    )
    assert response.status_code == 422



def test_sentinel2_processing_endpoint_selects_best_scene_and_blocks_advice(monkeypatch):
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 14.5], [49.11, 14.5], [49.11, 14.51],
            [49.1, 14.51], [49.1, 14.5],
        ]],
    }
    scenes = [
        {
            "item_id": "S2_OLDER_CLOUDIER",
            "acquired_at": "2025-11-02T07:00:00Z",
            "cloud_cover_percent": 8.0,
        },
        {
            "item_id": "S2_NEWER_CLEARER",
            "acquired_at": "2025-11-09T07:00:00Z",
            "cloud_cover_percent": 2.0,
        },
        {
            "item_id": "S2_NEWEST_SAME_CLOUD",
            "acquired_at": "2025-11-16T07:00:00Z",
            "cloud_cover_percent": 2.0,
        },
    ]
    monkeypatch.setattr(
        api, "search_copernicus_items",
        lambda *args: {
            "catalogue_url": "https://stac.dataspace.copernicus.eu/v1/search",
            "returned_items": len(scenes),
            "items": scenes,
        },
    )
    monkeypatch.setattr(api, "has_required_sentinel2_assets", lambda item: True)
    processed = {}

    def fake_process(item, intersects, minimum_valid_pixels):
        processed["item_id"] = item["item_id"]
        processed["minimum_valid_pixels"] = minimum_valid_pixels
        assert intersects == geometry
        return {
            "status": "USABLE_SURFACE_INDICATORS",
            "ndvi_median": 0.5,
            "ndmi_median": 0.2,
            "root_zone_soil_moisture_estimated": False,
        }

    monkeypatch.setattr(api, "process_sentinel2_item", fake_process)
    response = client.post(
        "/v1/earth-observation/sentinel-2/process",
        json={
            "intersects": geometry,
            "start_datetime": "2025-11-01T00:00:00Z",
            "end_datetime": "2025-11-30T23:59:59Z",
            "cloud_cover_max": 30,
            "minimum_valid_pixels": 40,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert processed == {
        "item_id": "S2_NEWEST_SAME_CLOUD",
        "minimum_valid_pixels": 40,
    }
    assert body["data"]["ndvi_median"] == 0.5
    assert body["operational_recommendation_allowed"] is False
    assert body["instruction"] is None
    assert body["scene_selection"]["candidate_count"] == 3


def test_sentinel2_processing_endpoint_returns_no_scene_without_download(monkeypatch):
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 14.5], [49.11, 14.5], [49.11, 14.51],
            [49.1, 14.51], [49.1, 14.5],
        ]],
    }
    monkeypatch.setattr(
        api, "search_copernicus_items",
        lambda *args: {"catalogue_url": "https://stac.dataspace.copernicus.eu/v1/search",
                       "returned_items": 1, "items": [{}]},
    )
    monkeypatch.setattr(api, "has_required_sentinel2_assets", lambda item: False)
    monkeypatch.setattr(
        api, "process_sentinel2_item",
        lambda *args: (_ for _ in ()).throw(AssertionError("download must not run")),
    )
    response = client.post(
        "/v1/earth-observation/sentinel-2/process",
        json={
            "intersects": geometry,
            "start_datetime": "2025-11-01T00:00:00Z",
            "end_datetime": "2025-11-30T23:59:59Z",
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "NO_PROCESSABLE_SCENE"
    assert response.json()["instruction"] is None



def test_sentinel2_monthly_time_series_selects_one_best_scene_per_month(monkeypatch):
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 14.5], [49.11, 14.5], [49.11, 14.51],
            [49.1, 14.51], [49.1, 14.5],
        ]],
    }
    scenes = [
        {"item_id": "NOV_CLOUDY", "acquired_at": "2025-11-02T07:00:00Z", "cloud_cover_percent": 8.0},
        {"item_id": "NOV_CLEAR_OLD", "acquired_at": "2025-11-09T07:00:00Z", "cloud_cover_percent": 2.0},
        {"item_id": "NOV_CLEAR_NEW", "acquired_at": "2025-11-16T07:00:00Z", "cloud_cover_percent": 2.0},
        {"item_id": "DEC_CLEAR", "acquired_at": "2025-12-03T07:00:00Z", "cloud_cover_percent": 4.0},
    ]
    monkeypatch.setattr(
        api,
        "search_copernicus_items_all_pages",
        lambda *args: {
            "items": scenes,
            "returned_items": len(scenes),
            "page_count": 1,
            "pagination_truncated": False,
            "has_more_results": False,
        },
    )
    monkeypatch.setattr(api, "has_required_sentinel2_assets", lambda item: True)
    processed = []

    def fake_process(item, intersects, minimum_valid_pixels):
        processed.append(item["item_id"])
        assert intersects == geometry
        assert minimum_valid_pixels == 40
        return {
            "status": "USABLE_SURFACE_INDICATORS",
            "ndvi_median": 0.45,
            "ndmi_median": 0.21,
            "root_zone_soil_moisture_estimated": False,
        }

    monkeypatch.setattr(api, "process_sentinel2_item", fake_process)
    response = client.post(
        "/v1/earth-observation/sentinel-2/time-series",
        json={
            "intersects": geometry,
            "start_datetime": "2025-11-01T00:00:00Z",
            "end_datetime": "2025-12-31T23:59:59Z",
            "minimum_valid_pixels": 40,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert processed == ["NOV_CLEAR_NEW", "DEC_CLEAR"]
    assert [item["month"] for item in body["observations"]] == ["2025-11", "2025-12"]
    assert body["status"] == "MONTHLY_TIME_SERIES_PROCESSED"
    assert body["summary"]["usable_scene_count"] == 2
    assert body["summary"]["cross_scene_averaging_performed"] is False
    assert body["summary"]["missing_months_are_not_interpolated"] is True
    assert body["operational_recommendation_allowed"] is False
    assert body["root_zone_soil_moisture_estimated"] is False


def test_sentinel2_monthly_time_series_marks_catalogue_truncation_as_partial(monkeypatch):
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 14.5], [49.11, 14.5], [49.11, 14.51],
            [49.1, 14.51], [49.1, 14.5],
        ]],
    }
    scenes = [
        {"item_id": "NOV_SCENE", "acquired_at": "2025-11-16T07:00:00Z", "cloud_cover_percent": 5.0},
    ]
    monkeypatch.setattr(
        api,
        "search_copernicus_items_all_pages",
        lambda *args: {
            "items": scenes,
            "returned_items": 1,
            "page_count": 10,
            "pagination_truncated": True,
            "has_more_results": True,
        },
    )
    monkeypatch.setattr(api, "has_required_sentinel2_assets", lambda item: True)
    monkeypatch.setattr(
        api,
        "process_sentinel2_item",
        lambda *args: {"status": "USABLE_SURFACE_INDICATORS"},
    )
    response = client.post(
        "/v1/earth-observation/sentinel-2/time-series",
        json={
            "intersects": geometry,
            "start_datetime": "2025-11-01T00:00:00Z",
            "end_datetime": "2025-11-30T23:59:59Z",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PARTIAL_TIME_SERIES"
    assert body["catalogue"]["pagination_truncated"] is True
    assert body["catalogue"]["has_more_results"] is True


def test_sentinel2_monthly_time_series_rejects_invalid_scene_failures_without_hiding_gaps(monkeypatch):
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [49.1, 14.5], [49.11, 14.5], [49.11, 14.51],
            [49.1, 14.51], [49.1, 14.5],
        ]],
    }
    scenes = [
        {"item_id": "NOV_SCENE", "acquired_at": "2025-11-16T07:00:00Z", "cloud_cover_percent": 5.0},
    ]
    monkeypatch.setattr(
        api,
        "search_copernicus_items_all_pages",
        lambda *args: {
            "items": scenes,
            "returned_items": 1,
            "page_count": 1,
            "pagination_truncated": False,
            "has_more_results": False,
        },
    )
    monkeypatch.setattr(api, "has_required_sentinel2_assets", lambda item: True)

    def fail_process(*args):
        raise api.Sentinel2ProcessingError("synthetic processing failure")

    monkeypatch.setattr(api, "process_sentinel2_item", fail_process)
    response = client.post(
        "/v1/earth-observation/sentinel-2/time-series",
        json={
            "intersects": geometry,
            "start_datetime": "2025-11-01T00:00:00Z",
            "end_datetime": "2025-11-30T23:59:59Z",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PARTIAL_TIME_SERIES"
    assert body["summary"]["failed_scene_count"] == 1
    assert body["observations"][0]["status"] == "PROCESSING_FAILED"
    assert body["observations"][0]["data"] is None


def _configure_pilot_identity(monkeypatch):
    from pilot_auth import hash_password

    monkeypatch.setenv("ROOTPULSE_PILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("ROOTPULSE_PILOT_USERNAME", "pilot-owner")
    monkeypatch.setenv("ROOTPULSE_PILOT_PASSWORD_HASH", hash_password("a-long-pilot-password-2026"))
    monkeypatch.setenv("ROOTPULSE_PILOT_JWT_SECRET", "s" * 48)
    return api.issue_access_token("pilot-owner", "s" * 48)


def test_service_token_cannot_access_persistent_farmer_records(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_API_TOKEN", "service-secret")
    response = client.get(
        "/v1/farms",
        headers={"Authorization": "Bearer service-secret"},
    )
    assert response.status_code == 403


def test_development_bypass_cannot_access_persistent_farmer_records():
    response = client.get("/v1/farms")
    assert response.status_code == 403


def test_verified_pilot_subject_reaches_farm_store_but_database_is_required(monkeypatch):
    token = _configure_pilot_identity(monkeypatch)
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)

    response = client.get(
        "/v1/farms",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 503
    assert "database" in response.json()["detail"].lower()


def test_farmer_create_request_rejects_client_supplied_owner_identity(monkeypatch):
    token = _configure_pilot_identity(monkeypatch)
    response = client.post(
        "/v1/farms",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "Test farm", "owner_subject": "attacker"},
    )
    assert response.status_code == 422


def test_farmer_routes_reject_invalid_or_missing_user_token(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_API_TOKEN", "service-secret")
    response = client.post(
        "/v1/farms",
        headers={"Authorization": "Bearer invalid-user-token"},
        json={"name": "Test farm"},
    )
    assert response.status_code == 401


def test_pilot_authentication_logs_signature_failure_without_logging_token(monkeypatch, caplog):
    import logging

    token = _configure_pilot_identity(monkeypatch)
    monkeypatch.setenv("ROOTPULSE_PILOT_JWT_SECRET", "different-secret-value-" + "x" * 32)
    caplog.set_level(logging.WARNING, logger="rootpulse.api")

    response = client.get(
        "/v1/farms",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert "reason=pilot_jwt_rejected" in caplog.text
    assert "Invalid pilot access token signature." in caplog.text
    assert token not in caplog.text


def test_pilot_authentication_logs_subject_mismatch_without_logging_identity(monkeypatch, caplog):
    import logging

    from pilot_auth import issue_access_token

    _configure_pilot_identity(monkeypatch)
    token = issue_access_token("unexpected-subject", "s" * 48)
    caplog.set_level(logging.WARNING, logger="rootpulse.api")

    response = client.get(
        "/v1/farms",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert "reason=pilot_subject_mismatch" in caplog.text
    assert "unexpected-subject" not in caplog.text
    assert token not in caplog.text


def test_pilot_login_token_authenticates_farmer_route_end_to_end(monkeypatch):
    # Exercise the actual login endpoint, then pass its returned token through
    # the same HTTPBearer dependency used by persistent farmer endpoints.
    _configure_pilot_identity(monkeypatch)
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)

    login = client.post(
        "/api/rootpulse/v1/auth/token",
        json={
            "username": "pilot-owner",
            "password": "a-long-pilot-password-2026",
        },
    )
    assert login.status_code == 200
    issued = login.json()
    assert issued["token_type"] == "Bearer"
    assert issued["expires_in"] == 1800
    assert issued["scope"] == "rootpulse:pilot"

    response = client.get(
        "/v1/farms",
        headers={"Authorization": f"Bearer {issued['access_token']}"},
    )
    # 503 proves authentication succeeded and the request reached the
    # persistence layer; 401 would mean the login-issued token was rejected.
    assert response.status_code == 503
    assert "database" in response.json()["detail"].lower()


def test_pilot_authentication_accepts_swagger_double_bearer_prefix(monkeypatch):
    # Swagger UI adds "Bearer " automatically. Accept one duplicated scheme
    # prefix when the caller also pasted it, while still verifying the JWT.
    token = _configure_pilot_identity(monkeypatch)
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)
    response = client.get(
        "/v1/farms",
        headers={"Authorization": f"Bearer Bearer {token}"},
    )

    # Authentication must succeed and reach the farmer store. With no
    # database configured by this test, the correct downstream result is 503,
    # not 401.
    assert response.status_code == 503
    assert "database" in response.json()["detail"].lower()


def test_pilot_authentication_logs_missing_bearer(monkeypatch, caplog):
    import logging

    _configure_pilot_identity(monkeypatch)
    caplog.set_level(logging.WARNING, logger="rootpulse.api")

    response = client.get("/v1/farms")

    assert response.status_code == 401
    assert "reason=missing_bearer" in caplog.text


def test_farm_input_requires_coordinate_pair_and_valid_timezone():
    with pytest.raises(Exception):
        api.FarmCreateRequest(name="Farm", latitude=15.0)
    with pytest.raises(Exception):
        api.FarmCreateRequest(name="Farm", timezone="Not/A_Real_Timezone")
    valid = api.FarmCreateRequest(
        name="  Farm A  ", latitude=15.0, longitude=44.0, timezone="Asia/Aden"
    )
    assert valid.name == "Farm A"
    assert valid.timezone == "Asia/Aden"


def test_field_operation_requires_timezone_aware_timestamp_and_valid_quantity():
    with pytest.raises(Exception):
        api.FarmOperationCreateRequest(
            type="IRRIGATION",
            occurred_at="2026-12-20T08:00:00",
            quantity_basis="MEASURED",
            water_depth_mm=10,
        )
    with pytest.raises(Exception):
        api.FarmOperationCreateRequest(
            type="OBSERVED_RAINFALL",
            occurred_at="2026-12-20T08:00:00Z",
            quantity_basis="NOT_QUANTIFIED",
        )


def test_farmer_persistence_routes_are_registered_on_host_gateway():
    registered = {
        (method, route.path)
        for route in api.app.routes
        for method in (getattr(route, "methods", None) or set())
    }
    expected = {
        ("POST", "/api/rootpulse/v1/farms"),
        ("GET", "/api/rootpulse/v1/farms"),
        ("PATCH", "/api/rootpulse/v1/farms/{farm_id}"),
        ("DELETE", "/api/rootpulse/v1/farms/{farm_id}"),
        ("POST", "/api/rootpulse/v1/farms/{farm_id}/plots"),
        ("GET", "/api/rootpulse/v1/farms/{farm_id}/plots"),
        ("POST", "/api/rootpulse/v1/farms/{farm_id}/operations"),
        ("GET", "/api/rootpulse/v1/farms/{farm_id}/operations"),
        ("POST", "/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate"),
        ("GET", "/api/rootpulse/v1/farms/{farm_id}/assessments"),
        ("GET", "/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/intelligence"),
    }
    assert expected.issubset(registered)



def test_field_operation_accepts_optional_stable_client_operation_id():
    from uuid import uuid4

    client_id = uuid4()
    request = api.FarmOperationCreateRequest(
        type="IRRIGATION",
        client_operation_id=str(client_id),
        occurred_at="2026-12-21T08:00:00Z",
        quantity_basis="MEASURED",
        water_depth_mm=8.5,
    )
    assert request.client_operation_id == client_id


def test_field_operation_rejects_invalid_client_operation_id():
    with pytest.raises(Exception):
        api.FarmOperationCreateRequest(
            type="IRRIGATION",
            client_operation_id="not-a-uuid",
            occurred_at="2026-12-21T08:00:00Z",
            quantity_basis="MEASURED",
            water_depth_mm=8.5,
        )



def test_saved_farmer_plot_assessment_replays_operations_and_persists_result(monkeypatch):
    from datetime import date
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id = uuid4()
    plot_id = uuid4()
    assessment_id = uuid4()
    operations = [{
        "operation_id": str(uuid4()),
        "type": "IRRIGATION",
        "occurred_at": "2026-12-20T08:00:00+00:00",
        "water_depth_mm": 8.5,
        "quantity_basis": "MEASURED",
    }]
    captured = {}

    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": "TOMATO",
        "planting_date": date(2026, 11, 1),
        "geometry_geojson": {
            "type": "Polygon",
            "coordinates": [[[49.1, 15.2], [49.11, 15.2],
                             [49.11, 15.21], [49.1, 15.21], [49.1, 15.2]],
            ],
        },
    })
    monkeypatch.setattr(api, "list_operations", lambda owner, requested_farm: operations)

    def fake_evaluate(farm_context, assessment_date, forecast_days, *, operations, water_balance):
        captured.update({
            "farm": farm_context,
            "assessment_date": assessment_date,
            "forecast_days": forecast_days,
            "operations": operations,
            "water_balance": water_balance,
        })
        return {
            "assessment_status": "COMPLETED",
            "collection": {"sources": {"weather": {"status": "AVAILABLE"}}},
            "assessment": {"evidence": {"weather": {"status": "AVAILABLE"}}},
        }

    def fake_create_assessment(owner, requested_farm, requested_plot, **kwargs):
        captured["persisted"] = {
            "owner": owner,
            "farm_id": requested_farm,
            "plot_id": requested_plot,
            **kwargs,
        }
        return {"assessment_id": assessment_id}

    monkeypatch.setattr(api, "evaluate_farm_evidence", fake_evaluate)
    monkeypatch.setattr(api, "create_assessment", fake_create_assessment)

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "assessment_date": "2026-12-21",
            "forecast_days": 7,
            "water_balance": {"initial_storage_mm": 30.0},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["assessment_id"] == str(assessment_id)
    assert body["persistence"] == "POSTGRESQL"
    assert body["operational_recommendation_allowed"] is False
    assert captured["operations"] == operations
    assert captured["water_balance"]["plot_id"] == str(plot_id)
    assert captured["water_balance"]["initial_storage_mm"] == 30.0
    assert captured["farm"]["crop_code"] == "TOMATO"
    assert captured["persisted"]["status"] == "COMPLETE"
    assert captured["persisted"]["result"]["assessment_status"] == "COMPLETED"


def test_saved_farmer_plot_assessment_runs_real_pipeline_with_synthetic_evidence(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id, assessment_id = uuid4(), uuid4(), uuid4()
    captured = {}
    collection = {
        "farm_id": str(farm_id),
        "crop_code": "TOMATO",
        "assessment_date": "2026-12-27",
        "farm_context": {
            "latitude": 15.2,
            "longitude": 49.1,
            "timezone": "Asia/Aden",
            "planting_date_iso": None,
        },
        "sources": {
            "weather": {
                "status": "AVAILABLE",
                "evidence": {
                    "source_id": "open_meteo_forecast",
                    "records": [
                        {"date": "2026-12-27", "et0_fao_evapotranspiration": 4.7,
                         "precipitation_sum": 0.0},
                        {"date": "2026-12-28", "et0_fao_evapotranspiration": 4.8,
                         "precipitation_sum": 0.0},
                    ],
                },
            },
        },
    }

    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm, "latitude": 15.2, "longitude": 49.1,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot, "crop_code": "TOMATO", "planting_date": None,
        "geometry_geojson": {
            "type": "Polygon",
            "coordinates": [[[49.1, 15.2], [49.11, 15.2],
                             [49.11, 15.21], [49.1, 15.21], [49.1, 15.2]]],
        },
    })
    monkeypatch.setattr(api, "list_operations", lambda owner, requested_farm: [])

    def fake_collect(farm_context, assessment_date, forecast_days):
        captured["farm_context"] = farm_context
        captured["assessment_date"] = assessment_date
        captured["forecast_days"] = forecast_days
        return collection

    def fake_assess(payload):
        captured["normalized_assessment"] = payload
        return {
            "overall_status": "EVIDENCE_REVIEW_ONLY",
            "evidence": {},
            "operational_recommendation_allowed": False,
        }

    def fake_spinup(**kwargs):
        return {
            "status": "DEFERRED",
            "reason": "SYNTHETIC_TEST_WITHOUT_HISTORICAL_STATE",
            "current_state_available": False,
            "operational_recommendation_allowed": False,
            "irrigation_instruction": None,
        }

    def fake_create_assessment(owner, requested_farm, requested_plot, **kwargs):
        captured["persisted"] = {
            "owner": owner, "farm_id": requested_farm, "plot_id": requested_plot, **kwargs
        }
        return {"assessment_id": assessment_id}

    monkeypatch.setattr(evidence_pipeline, "collect_farm_evidence", fake_collect)
    monkeypatch.setattr(evidence_pipeline, "assess_farm_evidence", fake_assess)
    monkeypatch.setattr(evidence_pipeline, "assemble_historical_root_zone_spinup", fake_spinup)
    monkeypatch.setattr(api, "create_assessment", fake_create_assessment)

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={"assessment_date": "2026-12-27", "forecast_days": 2},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["assessment_id"] == str(assessment_id)
    assert body["persistence"] == "POSTGRESQL"
    assert body["status"] == "COMPLETE"
    assert body["data"]["assessment_status"] == "COMPLETED"
    assert body["operational_recommendation_allowed"] is False
    assert captured["farm_context"]["crop_code"] == "TOMATO"
    assert captured["farm_context"]["timezone"] == "Asia/Aden"
    assert captured["forecast_days"] == 2
    assert captured["normalized_assessment"]["weather"]["valid_date"] == "2026-12-27"
    assert captured["persisted"]["farm_id"] == farm_id
    assert captured["persisted"]["plot_id"] == plot_id
    assert captured["persisted"]["provenance"]["operational_recommendation_allowed"] is False

def test_farmer_operation_endpoint_forwards_client_operation_id(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id = uuid4()
    operation_id = uuid4()
    captured = {}

    def fake_create_operation(owner, requested_farm_id, **kwargs):
        captured.update({"owner": owner, "farm_id": requested_farm_id, **kwargs})
        return {
            "operation_id": operation_id,
            "farm_id": requested_farm_id,
            "plot_id": None,
            "operation_type": kwargs["operation_type"],
            "occurred_at": kwargs["occurred_at"],
            "payload": kwargs["payload"],
            "created_at": datetime(2026, 12, 21, tzinfo=timezone.utc),
        }

    monkeypatch.setattr(api, "create_operation", fake_create_operation)
    response = client.post(
        f"/v1/farms/{farm_id}/operations",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "type": "IRRIGATION",
            "client_operation_id": str(operation_id),
            "occurred_at": "2026-12-21T08:00:00Z",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 8.5,
        },
    )

    assert response.status_code == 200
    assert captured["client_operation_id"] == operation_id
    assert response.json()["data"]["operation_id"] == str(operation_id)

def test_protected_endpoints_publish_swagger_bearer_authorization():
    schema = api.app.openapi()
    scheme = schema["components"]["securitySchemes"]["RootPulseBearer"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    operation = schema["paths"]["/v1/agronomy/farm-evidence/collect"]["post"]
    assert {"RootPulseBearer": []} in operation["security"]

    # Farmer persistence routes must expose the same bearer scheme in Swagger;
    # otherwise Swagger's Authorize dialog cannot attach the token to these calls.
    farm_list = schema["paths"]["/v1/farms"]["get"]
    farm_update = schema["paths"]["/v1/farms/{farm_id}"]["patch"]
    assert {"RootPulseBearer": []} in farm_list["security"]
    assert {"RootPulseBearer": []} in farm_update["security"]


def test_crop_independent_saved_plot_evidence_is_persisted_with_source_statuses(monkeypatch):
    from datetime import date
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id, snapshot_id = uuid4(), uuid4(), uuid4()
    captured = {}

    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": {
            "type": "Polygon",
            "coordinates": [[[49.1, 15.2], [49.11, 15.2],
                             [49.11, 15.21], [49.1, 15.21], [49.1, 15.2]]],
        },
    })

    def fake_start(owner, requested_farm, requested_plot, **kwargs):
        captured["start"] = {
            "owner": owner, "farm_id": requested_farm,
            "plot_id": requested_plot, **kwargs,
        }
        return {"snapshot_id": snapshot_id}

    def fake_collect(farm_context, assessment_date, forecast_days):
        captured["farm_context"] = farm_context
        captured["assessment_date"] = assessment_date
        captured["forecast_days"] = forecast_days
        return {
            "farm_id": str(farm_id),
            "crop_code": None,
            "assessment_date": assessment_date.isoformat(),
            "sources": {
                "weather": {"status": "AVAILABLE"},
                "sentinel2": {"status": "NO_VALID_DATA"},
            },
            "operational_recommendation_allowed": False,
        }

    def fake_complete(owner, requested_snapshot, **kwargs):
        captured["completed"] = {
            "owner": owner, "snapshot_id": requested_snapshot, **kwargs,
        }
        return {
            "snapshot_id": requested_snapshot,
            "status": kwargs["status"],
        }

    monkeypatch.setattr(api, "start_evidence_snapshot", fake_start)
    monkeypatch.setattr(api, "collect_farm_evidence", fake_collect)
    monkeypatch.setattr(api, "complete_evidence_snapshot", fake_complete)

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/evidence/collect",
        headers={"Authorization": f"Bearer {token}"},
        json={"assessment_date": "2026-12-24", "forecast_days": 7},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["snapshot_id"] == str(snapshot_id)
    assert body["status"] == "PARTIAL"
    assert body["source_statuses"] == {
        "weather": "AVAILABLE",
        "sentinel2": "NO_VALID_DATA",
    }
    assert body["persistence"] == "POSTGRESQL"
    assert body["operational_recommendation_allowed"] is False
    assert captured["farm_context"]["crop_code"] is None
    assert captured["farm_context"]["geometry"]["type"] == "Polygon"
    assert captured["start"]["trigger_type"] == "ON_DEMAND"
    assert captured["completed"]["source_statuses"]["sentinel2"] == "NO_VALID_DATA"


def test_evidence_refresh_job_requires_a_separate_scheduler_secret(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_SCHEDULER_TOKEN", "a" * 40)

    response = client.post(
        "/internal/jobs/farm-evidence-refresh",
        headers={"X-RootPulse-Scheduler-Token": "wrong-token"},
        json={"limit": 1, "min_interval_hours": 24},
    )

    assert response.status_code == 401


def test_scheduled_evidence_refresh_dry_run_checks_readiness_without_claiming_or_collecting(monkeypatch):
    scheduler_token = "d" * 48
    monkeypatch.setenv("ROOTPULSE_SCHEDULER_TOKEN", scheduler_token)
    captured = {}

    def count_due(**kwargs):
        captured["count_kwargs"] = kwargs
        return 3

    def must_not_claim(**kwargs):
        raise AssertionError("dry_run must never claim targets or create snapshots")

    def must_not_collect(*args, **kwargs):
        raise AssertionError("dry_run must never collect farm evidence")

    monkeypatch.setattr(api, "count_due_evidence_refresh_targets", count_due)
    monkeypatch.setattr(api, "claim_due_evidence_refresh_targets", must_not_claim)
    monkeypatch.setattr(api, "collect_farm_evidence", must_not_collect)

    response = client.post(
        "/internal/jobs/farm-evidence-refresh",
        headers={"X-RootPulse-Scheduler-Token": scheduler_token},
        json={"limit": 1, "min_interval_hours": 24, "dry_run": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "preview",
        "eligible_due_count": 3,
        "limit": 1,
        "min_interval_hours": 24,
        "no_targets_claimed": True,
        "no_snapshots_created": True,
        "no_evidence_collected": True,
        "operational_recommendation_allowed": False,
    }
    assert captured["count_kwargs"] == {"min_interval_hours": 24}


def test_scheduled_evidence_refresh_claims_and_persists_without_crop_code(monkeypatch):
    from datetime import date
    from uuid import uuid4

    scheduler_token = "b" * 48
    monkeypatch.setenv("ROOTPULSE_SCHEDULER_TOKEN", scheduler_token)
    farm_id, plot_id, snapshot_id = uuid4(), uuid4(), uuid4()
    captured = {}

    monkeypatch.setattr(api, "claim_due_evidence_refresh_targets", lambda **kwargs: [{
        "farm_id": farm_id,
        "plot_id": plot_id,
        "owner_subject": "farmer-1",
        "snapshot_id": snapshot_id,
        "assessment_date": date(2026, 12, 24),
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": {
            "type": "Polygon",
            "coordinates": [[[49.1, 15.2], [49.11, 15.2],
                             [49.11, 15.21], [49.1, 15.21], [49.1, 15.2]]],
        },
    }])
    def fake_collect(farm_context, assessment_date, forecast_days):
        captured["farm_context"] = farm_context
        captured["forecast_days"] = forecast_days
        return {"sources": {"weather": {"status": "AVAILABLE"}}}
    def fake_complete(owner, requested_snapshot, **kwargs):
        captured["persisted"] = {
            "owner": owner, "snapshot_id": requested_snapshot, **kwargs,
        }
    monkeypatch.setattr(api, "collect_farm_evidence", fake_collect)
    monkeypatch.setattr(api, "complete_evidence_snapshot", fake_complete)

    response = client.post(
        "/internal/jobs/farm-evidence-refresh",
        headers={"X-RootPulse-Scheduler-Token": scheduler_token},
        json={"limit": 1, "min_interval_hours": 24},
    )

    assert response.status_code == 200
    assert response.json()["claimed"] == 1
    assert response.json()["outcomes"][0]["snapshot_id"] == str(snapshot_id)
    assert captured["farm_context"]["crop_code"] is None
    assert captured["persisted"]["status"] == "COMPLETE"


def test_scheduled_evidence_failure_is_persisted_without_leaking_provider_details(monkeypatch):
    from datetime import date
    from uuid import uuid4

    scheduler_token = "c" * 48
    monkeypatch.setenv("ROOTPULSE_SCHEDULER_TOKEN", scheduler_token)
    snapshot_id = uuid4()
    monkeypatch.setattr(api, "claim_due_evidence_refresh_targets", lambda **kwargs: [{
        "farm_id": uuid4(),
        "plot_id": uuid4(),
        "owner_subject": "farmer-1",
        "snapshot_id": snapshot_id,
        "assessment_date": date(2026, 12, 26),
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": None,
    }])

    def fail_collection(*_args, **_kwargs):
        raise RuntimeError("provider secret and private response must not be persisted")

    captured = {}
    def fake_complete(owner, requested_snapshot, **kwargs):
        captured.update({
            "owner": owner,
            "snapshot_id": requested_snapshot,
            **kwargs,
        })

    monkeypatch.setattr(api, "collect_farm_evidence", fail_collection)
    monkeypatch.setattr(api, "complete_evidence_snapshot", fake_complete)

    response = client.post(
        "/internal/jobs/farm-evidence-refresh",
        headers={"X-RootPulse-Scheduler-Token": scheduler_token},
        json={"limit": 1, "min_interval_hours": 24},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["claimed"] == 1
    assert body["outcomes"] == [{
        "snapshot_id": str(snapshot_id),
        "status": "FAILED",
        "error_code": "RUNTIMEERROR",
    }]
    assert captured["status"] == "FAILED"
    assert captured["error_code"] == "RUNTIMEERROR"
    assert captured["result"] == {}
    assert captured["source_statuses"] == {"_collection": "FAILED"}
    assert "secret" not in response.text.lower()


def test_evidence_snapshot_status_requires_all_sources_available_for_complete():
    assert api._evidence_snapshot_status({"weather": "AVAILABLE"}) == "COMPLETE"
    assert api._evidence_snapshot_status({
        "weather": "AVAILABLE", "sentinel2": "NO_VALID_DATA"
    }) == "PARTIAL"
    assert api._evidence_snapshot_status({"sentinel2": "NO_VALID_DATA"}) == "FAILED"
    assert api._evidence_snapshot_status({}) == "FAILED"


def test_evidence_refresh_job_fails_closed_when_scheduler_secret_is_unset(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_SCHEDULER_TOKEN", raising=False)

    response = client.post(
        "/internal/jobs/farm-evidence-refresh",
        headers={"X-RootPulse-Scheduler-Token": "x" * 48},
        json={"limit": 1, "min_interval_hours": 24},
    )

    assert response.status_code == 503


def test_saved_plot_evidence_snapshot_detail_is_owner_scoped(monkeypatch):
    from datetime import date, datetime, timezone
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id, snapshot_id = uuid4(), uuid4(), uuid4()
    captured = {}

    def fake_get(owner, requested_farm, requested_plot, requested_snapshot):
        captured["scope"] = (owner, requested_farm, requested_plot, requested_snapshot)
        return {
            "snapshot_id": requested_snapshot,
            "farm_id": requested_farm,
            "plot_id": requested_plot,
            "assessment_date": date(2026, 12, 24),
            "trigger_type": "ON_DEMAND",
            "status": "PARTIAL",
            "result": {"sources": {"weather": {"status": "AVAILABLE"}}},
            "source_statuses": {"weather": "AVAILABLE"},
            "error_code": None,
            "started_at": datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc),
            "completed_at": datetime(2026, 12, 24, 8, 1, tzinfo=timezone.utc),
        }

    monkeypatch.setattr(api, "get_evidence_snapshot", fake_get)
    response = client.get(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/evidence/{snapshot_id}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["snapshot_id"] == str(snapshot_id)
    assert response.json()["data"]["result"]["sources"]["weather"]["status"] == "AVAILABLE"
    assert captured["scope"][1:] == (farm_id, plot_id, snapshot_id)
    assert response.json()["persistence"] == "POSTGRESQL"


def test_saved_plot_evidence_history_is_owner_scoped_and_bounded(monkeypatch):
    from datetime import date, datetime, timezone
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id, snapshot_id = uuid4(), uuid4(), uuid4()
    captured = {}

    def fake_list(owner, requested_farm, requested_plot, *, limit):
        captured["scope"] = (owner, requested_farm, requested_plot, limit)
        return [{
            "snapshot_id": snapshot_id,
            "assessment_date": date(2026, 12, 24),
            "trigger_type": "SCHEDULED",
            "status": "PARTIAL",
            "source_statuses": {"weather": "AVAILABLE", "sentinel2": "NO_VALID_DATA"},
            "error_code": None,
            "started_at": datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc),
            "completed_at": datetime(2026, 12, 24, 8, 1, tzinfo=timezone.utc),
        }]

    monkeypatch.setattr(api, "list_evidence_snapshots", fake_list)
    response = client.get(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/evidence?limit=1",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["data"][0]["source_statuses"]["sentinel2"] == "NO_VALID_DATA"
    assert captured["scope"][1:] == (farm_id, plot_id, 1)


def test_evidence_snapshot_api_routes_publish_authenticated_security():
    schema = api.app.openapi()
    collect = schema["paths"]["/v1/farms/{farm_id}/plots/{plot_id}/evidence/collect"]["post"]
    history = schema["paths"]["/v1/farms/{farm_id}/plots/{plot_id}/evidence"]["get"]
    detail = schema["paths"]["/v1/farms/{farm_id}/plots/{plot_id}/evidence/{snapshot_id}"]["get"]

    assert {"RootPulseBearer": []} in collect["security"]
    assert {"RootPulseBearer": []} in history["security"]
    assert {"RootPulseBearer": []} in detail["security"]
    assert "/internal/jobs/farm-evidence-refresh" not in schema["paths"]


def test_saved_plot_evidence_collection_returns_conflict_when_another_run_is_active(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()
    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": {
            "type": "Polygon",
            "coordinates": [[[49.1, 15.2], [49.11, 15.2],
                             [49.11, 15.21], [49.1, 15.21], [49.1, 15.2]]],
        },
    })
    def conflict(*args, **kwargs):
        raise api.FarmRecordConflict("active snapshot exists")
    monkeypatch.setattr(api, "start_evidence_snapshot", conflict)

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/evidence/collect",
        headers={"Authorization": f"Bearer {token}"},
        json={"assessment_date": "2026-12-24", "forecast_days": 7},
    )

    assert response.status_code == 409


def test_saved_plot_evidence_collection_returns_actionable_missing_farm_location(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()
    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": None,
        "longitude": None,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": None,
    })

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/evidence/collect",
        headers={"Authorization": f"Bearer {token}"},
        json={"assessment_date": "2026-12-27", "forecast_days": 7},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "FARM_LOCATION_REQUIRED"
    assert detail["field"] == "farm.latitude, farm.longitude"
    assert detail["request_id"]


def test_saved_plot_assessment_returns_actionable_missing_crop_and_location(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()
    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.2,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": None,
        "planting_date": None,
        "geometry_geojson": None,
    })

    response = client.post(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate",
        headers={"Authorization": f"Bearer {token}"},
        json={"assessment_date": "2026-12-27", "forecast_days": 7},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["error"] == "PLOT_CROP_REQUIRED"
    assert detail["field"] == "plot.crop_code"
    assert detail["request_id"]


def test_parcel_intelligence_reads_only_owner_scoped_saved_records(monkeypatch):
    from datetime import date
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()
    captured = {"collection_called": False}

    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.5,
        "longitude": 48.2,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": "TOMATO",
        "planting_date": date(2026, 10, 1),
    })

    def fake_snapshots(owner, requested_farm, requested_plot, *, limit):
        captured["snapshot_scope"] = (owner, requested_farm, requested_plot, limit)
        return []

    def fake_assessments(owner, requested_farm, requested_plot, *, limit):
        captured["assessment_scope"] = (owner, requested_farm, requested_plot)
        captured["assessment_limit"] = limit
        return []

    def fake_operations(owner, requested_farm):
        captured["operations_scope"] = (owner, requested_farm)
        return []

    def no_live_collection(*args, **kwargs):
        captured["collection_called"] = True
        raise AssertionError("Parcel intelligence GET must not collect live provider data.")

    monkeypatch.setattr(api, "list_evidence_snapshots", fake_snapshots)
    monkeypatch.setattr(api, "list_assessments", fake_assessments)
    monkeypatch.setattr(api, "list_operations", fake_operations)
    monkeypatch.setattr(api, "collect_farm_evidence", no_live_collection)

    response = client.get(
        f"/api/rootpulse/v1/farms/{farm_id}/plots/{plot_id}/intelligence?limit=12",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"]["status"] == "NO_COMPLETED_EVIDENCE_HISTORY"
    assert body["data"]["crop_context"]["crop_inference"]["status"] == "NOT_ASSESSED"
    assert body["live_collection_performed"] is False
    assert body["operational_recommendation_allowed"] is False
    assert captured["snapshot_scope"] == ("pilot-owner", farm_id, plot_id, 12)
    assert captured["assessment_scope"] == ("pilot-owner", farm_id, plot_id)
    assert captured["assessment_limit"] == 50
    assert captured["operations_scope"] == ("pilot-owner", farm_id)
    assert body["data"]["irrigation_event_intelligence"]["status"] == "NOT_ASSESSED"
    assert body["data"]["irrigation_event_intelligence"]["recorded_irrigation_operations"] == []
    assert captured["collection_called"] is False


def test_parcel_intelligence_hides_farm_and_plot_when_not_owned(monkeypatch):
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()

    def missing_plot(owner, requested_farm, requested_plot):
        raise api.FarmRecordNotFound("Plot was not found.")

    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.5,
        "longitude": 48.2,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", missing_plot)

    response = client.get(
        f"/v1/farms/{farm_id}/plots/{plot_id}/intelligence",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert "not owned" in response.json()["detail"].lower()


def test_parcel_intelligence_limit_is_bounded(monkeypatch):
    from datetime import date
    from uuid import uuid4

    token = _configure_pilot_identity(monkeypatch)
    farm_id, plot_id = uuid4(), uuid4()
    monkeypatch.setattr(api, "get_farm", lambda owner, requested_farm: {
        "farm_id": requested_farm,
        "latitude": 15.5,
        "longitude": 48.2,
        "timezone": "Asia/Aden",
    })
    monkeypatch.setattr(api, "get_plot", lambda owner, requested_farm, requested_plot: {
        "plot_id": requested_plot,
        "crop_code": "TOMATO",
        "planting_date": date(2026, 10, 1),
    })

    response = client.get(
        f"/v1/farms/{farm_id}/plots/{plot_id}/intelligence?limit=51",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "parcel_intelligence_rejected"


def test_parcel_intelligence_route_is_authenticated_and_in_openapi():
    route = api.app.openapi()["paths"][
        "/v1/farms/{farm_id}/plots/{plot_id}/intelligence"
    ]["get"]
    assert {"RootPulseBearer": []} in route["security"]
