from datetime import date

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
        {"scaleFactor": 0.1, "measureUnit": "mm", "measureCaption": "Actual EvapoTranspiration and Interception"},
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


def test_select_raster_never_uses_a_period_after_assessment_date(monkeypatch):
    client = WaPORV3Client()
    rasters = [
        WaPORRaster(
            "L1-RSM-D",
            f"WAPOR-3.L1-RSM-D.2026-12-D{dekad}",
            "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
            {},
        )
        for dekad in (1, 2, 3)
    ]
    monkeypatch.setattr(client, "list_rasters", lambda _mapset: rasters)

    before_d2_complete = client.select_raster(
        "L1-RSM-D", as_of_date=date(2026, 12, 17)
    )
    after_d2_complete = client.select_raster(
        "L1-RSM-D", as_of_date="2026-12-21"
    )
    end_of_month = client.select_raster(
        "L1-RSM-D", as_of_date=date(2026, 12, 31)
    )

    assert before_d2_complete.raster_code.endswith("D1")
    assert after_d2_complete.raster_code.endswith("D2")
    assert end_of_month.raster_code.endswith("D3")


def test_select_raster_rejects_explicit_future_or_unparseable_period(monkeypatch):
    client = WaPORV3Client()
    future = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D2",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {},
    )
    monkeypatch.setattr(client, "list_rasters", lambda _mapset: [future])

    with pytest.raises(WaPORUnavailableError, match="after the assessment date"):
        client.select_raster(
            "L1-RSM-D",
            future.raster_code,
            as_of_date=date(2026, 12, 17),
        )

    unparseable = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.UNKNOWN",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {},
    )
    monkeypatch.setattr(client, "list_rasters", lambda _mapset: [unparseable])
    with pytest.raises(WaPORUnavailableError, match="no verifiable dekadal period"):
        client.select_raster(
            "L1-RSM-D",
            unparseable.raster_code,
            as_of_date=date(2026, 12, 17),
        )


def test_sample_point_applies_scale_and_marks_result_as_context_only(
    tmp_path, monkeypatch
):
    path = tmp_path / "wapor-point.tif"
    make_geotiff(path, [[10, 20], [30, 40]], dtype="int16", unit="%")
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {
            "scaleFactor": 0.01,
            "measureUnit": "%",
            "measureCaption": "Relative Soil Moisture",
            "dimensions": [{
                "type": "TIME",
                "member": {
                    "startDate": "2026-12-01",
                    "endDate": "2026-12-10",
                    "code": "2026-12-D1",
                    "caption": "1st dekad of December 2026",
                },
            }],
        },
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)

    result = client.sample_point(
        "L1-RSM-D",
        {"type": "Point", "coordinates": [49.005, 14.995]},
    )

    assert result["value"] == pytest.approx(10.0)
    assert result["unit"] == "%"
    assert result["post_scale_multiplier"] == pytest.approx(100.0)
    assert result["unit_conversion"] == "SCALED_FRACTION_0_1_TO_PERCENT_X100"
    assert result["relative_root_zone_moisture_estimate"] is True
    assert result["not_volumetric_soil_moisture"] is True
    assert result["measure_caption"] == "Relative Soil Moisture"
    assert result["temporal_support"]["start_date"] == "2026-12-01"
    assert result["temporal_support"]["end_date"] == "2026-12-10"
    assert result["sampling_method"] == "CONTAINING_PIXEL"
    assert result["spatial_support"] == "ONE_PIXEL_AT_FARM_COORDINATE_NOT_PARCEL_MEAN"
    assert result["quality_status"] == "POINT_PIXEL_CONTEXT_ONLY"
    assert result["not_direct_root_zone_measurement"] is True
    assert result["operational_recommendation_allowed"] is False


def test_sample_point_rejects_nodata_and_outside_raster_pixels(tmp_path, monkeypatch):
    path = tmp_path / "wapor-point-nodata.tif"
    make_geotiff(path, [[10, -9999], [30, 40]], dtype="int16", unit="%")
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"scaleFactor": 0.1, "unit": "%"},
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)

    with pytest.raises(WaPORUnavailableError, match="no valid pixel"):
        client.sample_point(
            "L1-RSM-D",
            {"type": "Point", "coordinates": [49.015, 14.995]},
        )

    with pytest.raises(WaPORUnavailableError, match="outside"):
        client.sample_point(
            "L1-RSM-D",
            {"type": "Point", "coordinates": [50.0, 15.0]},
        )


def test_sample_point_requires_explicit_scale_for_integer_raster(tmp_path, monkeypatch):
    path = tmp_path / "wapor-point-no-scale.tif"
    make_geotiff(path, [[10, 20], [30, 40]], dtype="int16", unit="%")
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

    with pytest.raises(WaPORMetadataError, match="no explicit scale factor"):
        client.sample_point(
            "L1-RSM-D",
            {"type": "Point", "coordinates": [49.005, 14.995]},
        )


def test_sample_point_rejects_non_point_geometry():
    client = WaPORV3Client()
    with pytest.raises(ValueError, match="GeoJSON Point"):
        client.sample_point(
            "L1-RSM-D",
            {"type": "Polygon", "coordinates": []},
        )


def test_summarize_preserves_temporal_dimension_metadata(tmp_path, monkeypatch):
    path = tmp_path / "wapor-temporal.tif"
    make_geotiff(path, [[10, 20], [30, 40]])
    client = WaPORV3Client()
    raster = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {
            "unit": "%",
            "scaleFactor": 0.001,
            "measureCaption": "Relative Soil Moisture",
            "dimensions": [{
                "type": "TIME",
                "member": {
                    "startDate": "2026-12-01",
                    "endDate": "2026-12-10",
                    "code": "2026-12-D1",
                    "caption": "1st dekad of December 2026",
                },
            }],
        },
    )
    monkeypatch.setattr(client, "select_raster", lambda *_: raster)
    real_open = rasterio.open

    def local_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return real_open(path, *args, **kwargs)
        return real_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_v3_client.rasterio.open", local_open)
    result = client.summarize_polygon(
        "L1-RSM-D",
        mapping(box(49.0, 14.98, 49.02, 15.0)),
    )

    assert result["temporal_support"] == {
        "start_date": "2026-12-01",
        "end_date": "2026-12-10",
        "period_code": "2026-12-D1",
        "period_caption": "1st dekad of December 2026",
    }
    assert result["unit"] == "%"
    assert result["statistics"]["mean"] == pytest.approx(2.5)
    assert result["unit_conversion"] == "SCALED_FRACTION_0_1_TO_PERCENT_X100"



def test_select_raster_uses_declared_time_dimension_for_seasonal_products(monkeypatch):
    client = WaPORV3Client()
    seasonal = WaPORRaster(
        "L2-GBWP-S", "WAPOR-3.L2-GBWP-S.2026-season-1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"dimensions": [{"type": "TIME", "member": {
            "startDate": "2026-01-01", "endDate": "2026-06-30",
            "code": "2026-S1", "caption": "2026 first season",
        }}]},
    )
    monkeypatch.setattr(client, "list_rasters", lambda _mapset: [seasonal])
    assert client.select_raster("L2-GBWP-S", as_of_date=date(2026, 6, 30)) == seasonal
    with pytest.raises(WaPORUnavailableError, match="No WaPOR raster period"):
        client.select_raster("L2-GBWP-S", as_of_date=date(2026, 6, 29))
