import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping

from wapor_v3_client import (
    WaPORClientError,
    WaPORMetadataError,
    WaPORRaster,
    WaPORUnavailableError,
    WaPORV3Client,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def get(self, url, timeout):
        self.urls.append(url)
        return FakeResponse(self.payloads.pop(0))


def make_geotiff(path, values, dtype="float32", unit="mm", nodata=-9999):
    array = np.asarray(values, dtype=dtype)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=array.shape[0],
        width=array.shape[1],
        count=1,
        dtype=array.dtype,
        crs="EPSG:4326",
        transform=from_origin(49.0, 15.0, 0.01, 0.01),
        nodata=nodata,
    ) as dataset:
        dataset.write(array, 1)
        if unit:
            dataset.units = (unit,)


def test_collect_items_follows_only_allowlisted_pagination_links():
    session = FakeSession([
        {"response": {
            "items": [{"code": "L1-RSM-D", "caption": "Relative soil moisture"}],
            "links": [{"rel": "next", "href": "https://data.apps.fao.org/gismgr/api/v2/catalog/workspaces/WAPOR-3/mapsets?page=2"}],
        }},
        {"response": {
            "items": [{"code": "L1-RET-D", "caption": "Reference ET"}],
            "links": [],
        }},
    ])
    client = WaPORV3Client(session=session)

    records = client.list_mapsets()

    assert [item["code"] for item in records] == ["L1-RET-D", "L1-RSM-D"]
    assert len(session.urls) == 2


def test_catalog_rejects_pagination_link_to_untrusted_host():
    session = FakeSession([{"response": {
        "items": [],
        "links": [{"rel": "next", "href": "https://evil.example/steal"}],
    }}])
    client = WaPORV3Client(session=session)

    with pytest.raises(WaPORClientError):
        client.list_mapsets()


def test_list_rasters_accepts_only_allowlisted_fao_cog_urls():
    session = FakeSession([{"response": {
        "items": [
            {
                "code": "WAPOR-3.L1-RSM-D.2026-12-D1",
                "downloadUrl": "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
            },
            {
                "code": "WAPOR-3.L1-RSM-D.2026-12-D2",
                "downloadUrl": "https://evil.example/raster.tif",
            },
        ],
        "links": [],
    }}])
    client = WaPORV3Client(session=session)

    rasters = client.list_rasters("L1-RSM-D")

    assert len(rasters) == 1
    assert rasters[0].raster_code.endswith("D1")


def test_summarize_polygon_reads_units_and_applies_explicit_scale(
    tmp_path, monkeypatch
):
    path = tmp_path / "wapor.tif"
    make_geotiff(path, [[10, 20], [30, -9999]])
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-AETI-D",
        "WAPOR-3.L1-AETI-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"scaleFactor": 0.1, "unit": "mm"},
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)

    result = client.summarize_polygon(
        "L1-AETI-D",
        mapping(box(49.0, 14.98, 49.02, 15.0)),
    )

    assert result["unit"] == "mm"
    assert result["statistics"]["mean"] == pytest.approx(2.0)
    assert result["valid_pixel_count"] == 3
    assert result["valid_pixel_fraction"] == pytest.approx(0.75)
    assert result["quality_status"] == "SPATIAL_SUPPORT_AVAILABLE"
    assert result["evidence_class"] == "REMOTE_SENSING_ESTIMATE"
    assert result["not_direct_root_zone_measurement"] is True


def test_summarize_uses_embedded_geotiff_band_scale(tmp_path, monkeypatch):
    path = tmp_path / "wapor-band-scale.tif"
    make_geotiff(path, [[10, 20], [30, 40]])
    with rasterio.open(path, "r+") as dataset:
        dataset.scales = (0.1,)
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-AETI-D",
        "WAPOR-3.L1-AETI-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"unit": "mm"},
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)
    result = client.summarize_polygon(
        "L1-AETI-D",
        mapping(box(49.0, 14.98, 49.02, 15.0)),
    )

    assert result["scale_factor"] == pytest.approx(0.1)
    assert result["statistics"]["mean"] == pytest.approx(2.5)


def test_integer_raster_without_scale_factor_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "wapor-integer.tif"
    make_geotiff(path, [[10, 20], [30, 40]], dtype="int16")
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"unit": "%"},
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)

    with pytest.raises(WaPORMetadataError):
        client.summarize_polygon(
            "L1-RSM-D",
            mapping(box(49.0, 14.98, 49.02, 15.0)),
        )


def test_summarize_polygon_rejects_point_geometry():
    client = WaPORV3Client()
    with pytest.raises(ValueError):
        client.summarize_polygon("L1-RSM-D", {"type": "Point", "coordinates": [49, 15]})


def test_missing_raster_selection_is_not_silently_replaced():
    client = WaPORV3Client(session=FakeSession([{"response": {"items": [], "links": []}}]))
    with pytest.raises(WaPORUnavailableError):
        client.select_raster("L1-RSM-D", "WAPOR-3.L1-RSM-D.2026-12-D1")
