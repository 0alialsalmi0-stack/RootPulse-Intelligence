import os
import shutil

import numpy as np
import rasterio
import pytest
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

import sentinel2_pipeline as pipeline


def _write_tif(path, array, transform, crs="EPSG:32639", dtype="float32", scale=None, nodata=None):
    with rasterio.open(
        path, "w", driver="GTiff", height=array.shape[0], width=array.shape[1],
        count=1, dtype=dtype, crs=crs, transform=transform, nodata=nodata,
    ) as dst:
        dst.write(array.astype(dtype), 1)
        if scale is not None:
            dst.scales = (scale,)
            dst.offsets = (0.0,)


def test_processes_real_geotiff_fixtures_with_grid_alignment_and_scl_mask(tmp_path, monkeypatch):
    # The fixture uses projected 10 m B04/B08 and 20 m B11/SCL rasters.
    # This tests the real Rasterio warp/mask path without external network access.
    transform10 = from_origin(500000, 160, 10, 10)
    transform20 = from_origin(500000, 160, 20, 20)
    source_paths = {
        "B04": tmp_path / "source_B04.tif",
        "B08": tmp_path / "source_B08.tif",
        "B11": tmp_path / "source_B11.tif",
        "SCL": tmp_path / "source_SCL.tif",
    }
    _write_tif(source_paths["B04"], np.full((16, 16), 2000), transform10, dtype="uint16", scale=0.0001)
    _write_tif(source_paths["B08"], np.full((16, 16), 6000), transform10, dtype="uint16", scale=0.0001)
    _write_tif(source_paths["B11"], np.full((8, 8), 3000), transform20, dtype="uint16", scale=0.0001)
    scl = np.full((8, 8), 4, dtype="uint8")
    scl[0, 0] = 9  # high-probability cloud; must be excluded after nearest-neighbour warp.
    _write_tif(source_paths["SCL"], scl, transform20, dtype="uint8")

    projected_aoi = {
        "type": "Polygon",
        "coordinates": [[
            [500010, 150], [500150, 150], [500150, 10],
            [500010, 10], [500010, 150],
        ]],
    }
    aoi = transform_geom("EPSG:32639", "EPSG:4326", projected_aoi)

    def fake_download(url, destination, token, session):
        key = url.rsplit("/", 1)[-1].split(".")[0]
        shutil.copyfile(source_paths[key], destination)
        return destination.stat().st_size

    monkeypatch.delenv("CDSE_USERNAME", raising=False)
    monkeypatch.delenv("CDSE_PASSWORD", raising=False)
    monkeypatch.setattr(pipeline, "_download_asset", fake_download)

    item = {
        "item_id": "S2A_TEST",
        "collection": "sentinel-2-l2a",
        "acquired_at": "2025-11-02T07:15:00Z",
        "assets": {
            key: {
                "href": f"https://eodata.dataspace.copernicus.eu/test/{key}.tif",
                "raster:bands": [{"scale": 0.0001, "offset": 0}],
            }
            for key in ("B04", "B08", "B11", "SCL")
        },
    }
    result = pipeline.process_sentinel2_item(item, aoi, minimum_valid_pixels=25)
    assert result["status"] == "USABLE_SURFACE_INDICATORS"
    assert result["item_id"] == "S2A_TEST"
    assert result["ndvi_median"] == pytest.approx(0.5, abs=1e-6)
    assert result["ndmi_median"] == pytest.approx(1 / 3, abs=1e-6)
    assert result["grid_resolution_m"] == pytest.approx(10)
    assert result["resampling"]["B11"] == "bilinear_20m_to_B08_10m_grid"
    assert result["root_zone_soil_moisture_estimated"] is False
    assert result["operational_recommendation_allowed"] is False


def test_rejects_non_https_or_unapproved_asset_hosts():
    for url in (
        "http://eodata.dataspace.copernicus.eu/file.tif",
        "https://example.com/file.tif",
        "https://user:pass@eodata.dataspace.copernicus.eu/file.tif",
    ):
        try:
            pipeline._safe_asset_url(url)
        except pipeline.Sentinel2ProcessingError:
            pass
        else:
            raise AssertionError(f"Unsafe URL was accepted: {url}")


def test_refuses_unscaled_integer_reflectance(tmp_path):
    path = tmp_path / "unscaled.tif"
    _write_tif(path, np.full((3, 3), 5000), from_origin(0, 30, 10, 10), dtype="uint16")
    with rasterio.open(path) as src:
        try:
            pipeline._reflectance_scale(src, None, "B04")
        except pipeline.Sentinel2ProcessingError as exc:
            assert "scale metadata" in str(exc)
        else:
            raise AssertionError("Unscaled integer reflectance must be rejected.")


def test_float_scale_probe_reads_only_a_bounded_window():
    class FakeDataset:
        dtypes = ("float32",)
        scales = (1.0,)
        offsets = (0.0,)
        width = 10000
        height = 10000

        def __init__(self):
            self.read_kwargs = None

        def read(self, band, **kwargs):
            self.read_kwargs = kwargs
            return np.ma.array([[0.2, 0.4], [0.6, 0.8]], dtype=np.float32)

    dataset = FakeDataset()
    scale, offset = pipeline._reflectance_scale(dataset, None, "B04")
    assert scale == 1.0
    assert offset == 0.0
    assert "window" in dataset.read_kwargs
    assert dataset.read_kwargs["window"].width <= 256
    assert dataset.read_kwargs["window"].height <= 256


def test_requires_all_four_processing_assets():
    item = {
        "collection": "sentinel-2-l2a",
        "assets": {"B04": {"href": "https://eodata.dataspace.copernicus.eu/B04.tif"}},
    }
    try:
        pipeline._asset_href(item, "B08")
    except pipeline.Sentinel2ProcessingError:
        pass
    else:
        raise AssertionError("Missing required band was accepted.")



def test_resolves_https_alternate_when_primary_asset_is_s3():
    item = {
        "assets": {
            "B04_10m": {
                "href": "s3://eodata/Sentinel-2/test/B04.jp2",
                "raster:bands": [{"scale": 0.0001, "offset": 0}],
                "alternate": {
                    "odata": {
                        "href": "https://zipper.dataspace.copernicus.eu/odata/v1/test/B04.jp2",
                        "type": "image/jp2",
                    }
                },
            }
        }
    }
    asset = pipeline._asset_record(item, "B04")
    assert asset["href"] == "https://zipper.dataspace.copernicus.eu/odata/v1/test/B04.jp2"
    assert asset["raster:bands"][0]["scale"] == 0.0001


def test_accepts_standard_stac_common_name_asset_aliases():
    item = {
        "assets": {
            "red": {"href": "https://eodata.dataspace.copernicus.eu/B04.tif"},
            "nir": {"href": "https://eodata.dataspace.copernicus.eu/B08.tif"},
            "swir16": {"href": "https://eodata.dataspace.copernicus.eu/B11.jp2"},
            "scl": {"href": "https://eodata.dataspace.copernicus.eu/SCL.jp2"},
        }
    }
    assert pipeline.has_required_sentinel2_assets(item) is True



def test_parses_authoritative_l2a_product_calibration_xml():
    xml = b"""<?xml version="1.0"?>
    <n1:Level-2A_User_Product xmlns:n1="urn:test">
      <n1:General_Info>
        <n1:Product_Image_Characteristics>
          <n1:QUANTIFICATION_VALUE>10000</n1:QUANTIFICATION_VALUE>
          <n1:BOA_ADD_OFFSET_VALUES_LIST>
            <n1:BOA_ADD_OFFSET band_id="3">-1000</n1:BOA_ADD_OFFSET>
            <n1:BOA_ADD_OFFSET band_id="7">-1000</n1:BOA_ADD_OFFSET>
            <n1:BOA_ADD_OFFSET band_id="11">-1000</n1:BOA_ADD_OFFSET>
          </n1:BOA_ADD_OFFSET_VALUES_LIST>
        </n1:Product_Image_Characteristics>
      </n1:General_Info>
    </n1:Level-2A_User_Product>"""
    calibration = pipeline.parse_l2a_reflectance_calibration(xml)
    assert calibration["quantification_value"] == 10000
    assert calibration["bands"]["B04"]["scale"] == pytest.approx(0.0001)
    assert calibration["bands"]["B08"]["offset"] == pytest.approx(-0.1)
    assert calibration["bands"]["B11"]["band_id"] == 11
    # DN=5000 with the product-defined -1000 offset becomes 0.4 reflectance.
    dn = 5000
    assert dn * calibration["bands"]["B08"]["scale"] + calibration["bands"]["B08"]["offset"] == pytest.approx(0.4)


def test_refuses_product_calibration_when_required_band_offset_is_missing():
    xml = b"""<Level-2A_User_Product>
      <General_Info><Product_Image_Characteristics>
        <QUANTIFICATION_VALUE>10000</QUANTIFICATION_VALUE>
        <BOA_ADD_OFFSET_VALUES_LIST>
          <BOA_ADD_OFFSET band_id="3">-1000</BOA_ADD_OFFSET>
          <BOA_ADD_OFFSET band_id="7">-1000</BOA_ADD_OFFSET>
        </BOA_ADD_OFFSET_VALUES_LIST>
      </Product_Image_Characteristics></General_Info>
    </Level-2A_User_Product>"""
    with pytest.raises(pipeline.Sentinel2ProcessingError, match="B11"):
        pipeline.parse_l2a_reflectance_calibration(xml)


def test_reflectance_calibration_is_used_when_raster_has_no_scale(tmp_path):
    path = tmp_path / "uncalibrated.tif"
    _write_tif(path, np.full((2, 2), 5000), from_origin(0, 20, 10, 10), dtype="uint16")
    calibration = {"B08": {"scale": 0.0001, "offset": -0.1}}
    with rasterio.open(path) as src:
        scale, offset = pipeline._reflectance_scale(src, None, "B08", calibration)
    assert scale == pytest.approx(0.0001)
    assert offset == pytest.approx(-0.1)


def test_cdse_client_credentials_are_used_for_sentinel2(monkeypatch):
    observed = {}

    def fake_token(session, client_id, client_secret):
        observed.update(session=session, client_id=client_id, client_secret=client_secret)
        return "machine-access-token"

    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "test-client")
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_SECRET", "test-secret")
    monkeypatch.delenv("CDSE_USERNAME", raising=False)
    monkeypatch.delenv("CDSE_PASSWORD", raising=False)
    monkeypatch.setattr(pipeline, "get_cdse_client_token", fake_token)

    session = object()
    assert pipeline._get_access_token(session) == "machine-access-token"
    assert observed == {
        "session": session,
        "client_id": "test-client",
        "client_secret": "test-secret",
    }


def test_cdse_partial_machine_credentials_fail_closed(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "test-client")
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("CDSE_USERNAME", raising=False)
    monkeypatch.delenv("CDSE_PASSWORD", raising=False)

    with pytest.raises(
        pipeline.Sentinel2ProcessingError,
        match="must be configured together",
    ):
        pipeline._get_access_token(object())

def test_cdse_client_credentials_are_used_for_machine_authentication(monkeypatch):
    observed = {}
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'access_token': 'machine-token'}
    class Session:
        def post(self, url, **kwargs):
            observed['url'] = url
            observed['data'] = kwargs['data']
            return Response()
    monkeypatch.setenv('ROOTPULSE_CDSE_CLIENT_ID', 'client-id')
    monkeypatch.setenv('ROOTPULSE_CDSE_CLIENT_SECRET', 'client-secret')
    monkeypatch.delenv('CDSE_USERNAME', raising=False)
    monkeypatch.delenv('CDSE_PASSWORD', raising=False)
    monkeypatch.setattr(pipeline, 'request_with_retries', lambda session, method, url, **kwargs: session.post(url, **kwargs))
    assert pipeline._get_access_token(Session()) == 'machine-token'
    assert observed['data'] == {'client_id': 'client-id', 'client_secret': 'client-secret', 'grant_type': 'client_credentials'}

def test_cdse_partial_machine_credentials_fail_closed(monkeypatch):
    monkeypatch.setenv('ROOTPULSE_CDSE_CLIENT_ID', 'client-id')
    monkeypatch.delenv('ROOTPULSE_CDSE_CLIENT_SECRET', raising=False)
    monkeypatch.delenv('CDSE_USERNAME', raising=False)
    monkeypatch.delenv('CDSE_PASSWORD', raising=False)
    with pytest.raises(pipeline.Sentinel2ProcessingError, match='must be configured together'):
        pipeline._get_access_token(object())

def test_asset_http_failure_reports_status_and_host_without_url(monkeypatch, tmp_path):
    class Response:
        status_code = 403
        headers = {}
        def raise_for_status(self):
            raise requests.HTTPError(response=self)
        def close(self):
            pass
    import requests
    monkeypatch.setattr(pipeline, 'request_with_retries', lambda *args, **kwargs: Response())
    with requests.Session() as session:
        with pytest.raises(pipeline.Sentinel2ProcessingError, match='status 403 at zipper.dataspace.copernicus.eu'):
            pipeline._download_asset('https://zipper.dataspace.copernicus.eu/private?token=secret', tmp_path / 'asset.jp2', 'token', session)