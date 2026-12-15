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
