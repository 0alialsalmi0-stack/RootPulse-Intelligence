import json
import math

import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

import sentinelhub_process_client as client


AOI = {
    "type": "Polygon",
    "coordinates": [[
        [49.1200, 14.5400],
        [49.1201, 14.5400],
        [49.1201, 14.5401],
        [49.1200, 14.5401],
        [49.1200, 14.5400],
    ]],
}


class FakeResponse:
    status_code = 200

    def __init__(self, content):
        self.content = content
        self.closed = False

    def raise_for_status(self):
        return None

    def close(self):
        self.closed = True


def _tiff_bytes(count, width, height, crs, bounds, resolution, arrays):
    west, south, east, north = bounds
    transform = from_origin(west, south + height * resolution, resolution, resolution)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            width=width,
            height=height,
            count=count,
            dtype="float32",
            crs=crs,
            transform=transform,
        ) as dataset:
            for index, array in enumerate(arrays, start=1):
                dataset.write(np.asarray(array, dtype="float32"), index)
        return memory.read()


def _dimensions(resolution):
    _, bounds, _ = client._projected_aoi(AOI)
    west, south, east, north = bounds
    return (
        math.ceil((east - west) / resolution),
        math.ceil((north - south) / resolution),
        bounds,
    )


def test_sentinel2_process_api_returns_masked_ndvi_and_ndmi(monkeypatch):
    resolution = 5
    width, height, bounds = _dimensions(resolution)
    _, _, crs = client._projected_aoi(AOI)
    arrays = [
        np.full((height, width), 0.2),
        np.full((height, width), 0.6),
        np.full((height, width), 0.3),
        np.full((height, width), 4),
        np.ones((height, width)),
    ]
    content = _tiff_bytes(5, width, height, crs, bounds, resolution, arrays)
    observed = {}

    monkeypatch.setattr(client, "_access_token", lambda session: "test-token")

    def fake_request(session, method, url, **kwargs):
        observed["method"] = method
        observed["url"] = url
        observed["request"] = kwargs["json"]
        observed["authorization"] = kwargs["headers"]["Authorization"]
        return FakeResponse(content)

    monkeypatch.setattr(client, "request_with_retries", fake_request)
    result = client.fetch_sentinel2_surface_indicators(
        AOI,
        "2025-11-19T07:10:09Z",
        "2025-11-19T07:12:09Z",
        resolution_m=resolution,
        minimum_valid_pixels=1,
    )

    assert result["status"] == "USABLE_SURFACE_INDICATORS"
    assert result["ndvi_median"] == pytest.approx(0.5)
    assert result["ndmi_median"] == pytest.approx(1 / 3)
    assert result["spatial_summary_layout"] == "EQUAL_PIXEL_GRID_2X2"
    assert result["subregion_summaries"]["status"] == "SUBREGION_SCREENING_AVAILABLE"
    assert result["subregion_summaries"]["usable_subregion_count"] == 2
    assert sum(
        item["status"] == "USABLE_SUBREGION_INDICATORS"
        for item in result["subregion_summaries"]["subregions"]
    ) == 2
    assert sum(
        item["status"] == "INSUFFICIENT_VALID_PIXELS"
        for item in result["subregion_summaries"]["subregions"]
    ) == 2
    assert result["root_zone_soil_moisture_estimated"] is False
    assert result["operational_recommendation_allowed"] is False
    assert observed["method"] == "post"
    assert observed["authorization"] == "Bearer test-token"
    assert observed["request"]["input"]["data"][0]["type"] == "sentinel-2-l2a"
    assert observed["request"]["input"]["data"][0]["dataFilter"]["maxCloudCoverage"] == 80
    json.dumps(result, allow_nan=False)


def test_sentinel1_process_api_requests_terrain_corrected_gamma0(monkeypatch):
    resolution = 5
    width, height, bounds = _dimensions(resolution)
    _, _, crs = client._projected_aoi(AOI)
    arrays = [
        np.full((height, width), 0.1),
        np.full((height, width), 0.01),
        np.full((height, width), 35),
        np.ones((height, width)),
        np.zeros((height, width)),
        np.ones((height, width)),
    ]
    content = _tiff_bytes(6, width, height, crs, bounds, resolution, arrays)
    observed = {}

    monkeypatch.setattr(client, "_access_token", lambda session: "test-token")

    def fake_request(session, method, url, **kwargs):
        observed["request"] = kwargs["json"]
        return FakeResponse(content)

    monkeypatch.setattr(client, "request_with_retries", fake_request)
    result = client.fetch_sentinel1_terrain_corrected_backscatter(
        AOI,
        "2025-11-19T07:10:09Z",
        "2025-11-19T07:12:09Z",
        resolution_m=resolution,
        minimum_valid_pixels=1,
    )

    assert result["status"] == "USABLE_TERRAIN_CORRECTED_BACKSCATTER"
    assert result["backscatter_coefficient"] == "GAMMA0_TERRAIN"
    assert result["orthorectified"] is True
    assert result["gamma0_vv_db_median"] == pytest.approx(-10.0)
    assert result["gamma0_vh_db_median"] == pytest.approx(-20.0)
    assert result["vv_vh_ratio_db_median"] == pytest.approx(10.0)
    assert result["radar_shadow_mask_applied"] is True
    assert result["radar_shadow_rejected_pixel_count"] == 0
    assert result["mean_scattering_area"] == pytest.approx(1.0)
    assert result["root_zone_soil_moisture_estimated"] is False
    data = observed["request"]["input"]["data"][0]
    assert data["type"] == "sentinel-1-grd"
    assert data["processing"]["backCoeff"] == "GAMMA0_TERRAIN"
    assert data["processing"]["orthorectify"] == "true"
    assert data["processing"]["demInstance"] == "COPERNICUS_30"
    assert data["processing"]["speckleFilter"]["type"] == "LEE"
    json.dumps(result, allow_nan=False)


def test_cdse_process_client_auth_requires_both_credentials(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "client-id")
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)
    with pytest.raises(client.SentinelHubProcessError, match="are required"):
        client._access_token(None)


def test_cdse_process_client_supports_render_username_password_fallback(monkeypatch):
    class AuthResponse:
        status_code = 200

        def __init__(self):
            self.closed = False

        def json(self):
            return {"access_token": "user-flow-token"}

        def raise_for_status(self):
            return None

        def close(self):
            self.closed = True

    observed = {}
    response = AuthResponse()

    def fake_request(session, method, url, **kwargs):
        observed.update(method=method, url=url, data=kwargs["data"])
        return response

    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("CDSE_USERNAME", "server-user")
    monkeypatch.setenv("CDSE_PASSWORD", "server-password")
    monkeypatch.setattr(client, "request_with_retries", fake_request)

    assert client._access_token(object()) == "user-flow-token"
    assert observed["method"] == "post"
    assert observed["data"]["grant_type"] == "password"
    assert observed["data"]["client_id"] == "cdse-public"
    assert response.closed is True


def test_cdse_process_client_rejects_partial_user_credentials(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_ID", raising=False)
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("CDSE_USERNAME", "server-user")
    monkeypatch.delenv("CDSE_PASSWORD", raising=False)

    with pytest.raises(client.SentinelHubProcessError, match="required together"):
        client._access_token(object())


def test_sentinel1_process_api_excludes_radar_shadow_pixels(monkeypatch):
    resolution = 5
    width, height, bounds = _dimensions(resolution)
    _, _, crs = client._projected_aoi(AOI)
    arrays = [
        np.full((height, width), 0.1),
        np.full((height, width), 0.01),
        np.full((height, width), 35),
        np.ones((height, width)),
        np.ones((height, width)),
        np.ones((height, width)),
    ]
    content = _tiff_bytes(6, width, height, crs, bounds, resolution, arrays)
    monkeypatch.setattr(client, "_access_token", lambda session: "test-token")
    monkeypatch.setattr(
        client,
        "request_with_retries",
        lambda session, method, url, **kwargs: FakeResponse(content),
    )

    with pytest.raises(client.SentinelHubProcessError, match="only 0 valid AOI pixels"):
        client.fetch_sentinel1_terrain_corrected_backscatter(
            AOI,
            "2025-11-19T07:10:09Z",
            "2025-11-19T07:12:09Z",
            resolution_m=resolution,
            minimum_valid_pixels=1,
        )
