import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box, mapping

from wapor_v3_client import WaPORRaster, WaPORMetadataError
from wapor_polygon_live_acceptance import _independent_rasterio_summary


def _write_raster(path, values, dtype="float32", unit="mm", nodata=-9999):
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


def _local_open(monkeypatch, local_path):
    original_open = rasterio.open

    def patched_open(uri, *args, **kwargs):
        if str(uri).startswith("/vsicurl/"):
            return original_open(local_path, *args, **kwargs)
        return original_open(uri, *args, **kwargs)

    monkeypatch.setattr("wapor_polygon_live_acceptance.rasterio.open", patched_open)


def test_independent_rasterio_summary_applies_scale_and_preserves_nodata(tmp_path, monkeypatch):
    path = tmp_path / "wapor-independent.tif"
    _write_raster(path, [[10, 20], [30, -9999]])
    _local_open(monkeypatch, path)
    raster = WaPORRaster(
        "L1-AETI-D",
        "WAPOR-3.L1-AETI-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"scaleFactor": 0.1, "measureUnit": "mm"},
    )

    result = _independent_rasterio_summary(
        raster,
        mapping(box(49.0, 14.98, 49.02, 15.0)),
    )

    assert result["unit"] == "mm"
    assert result["scale_factor"] == pytest.approx(0.1)
    assert result["scale_offset"] == pytest.approx(0.0)
    assert result["statistics"]["mean"] == pytest.approx(2.0)
    assert result["statistics"]["median"] == pytest.approx(2.0)
    assert result["valid_pixel_count"] == 3
    assert result["pixels_inside_polygon"] == 4
    assert result["valid_pixel_fraction"] == pytest.approx(0.75)


def test_independent_rasterio_summary_rejects_integer_cog_without_scale(tmp_path, monkeypatch):
    path = tmp_path / "wapor-independent-integer.tif"
    _write_raster(path, [[10, 20], [30, 40]], dtype="int16")
    _local_open(monkeypatch, path)
    raster = WaPORRaster(
        "L1-RSM-D",
        "WAPOR-3.L1-RSM-D.2026-12-D1",
        "https://storage.googleapis.com/fao-gismgr-wapor-3-data/raster.tif",
        {"measureUnit": "%"},
    )

    with pytest.raises(WaPORMetadataError, match="no explicit scale"):
        _independent_rasterio_summary(
            raster,
            mapping(box(49.0, 14.98, 49.02, 15.0)),
        )
