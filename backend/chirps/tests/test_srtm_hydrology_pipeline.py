from __future__ import annotations

import shutil

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform

import srtm_hydrology_pipeline as pipeline


def test_pipeline_persists_hydrology_rasters_without_claiming_operational_advice(tmp_path, monkeypatch):
    dem_path = tmp_path / "srtm_catchment_projected.tif"
    rows, cols = np.mgrid[0:12, 0:12]
    dem = (300 + rows * 0.2 + (11 - cols) * 1.5).astype("float32")
    with rasterio.open(
        dem_path, "w", driver="GTiff", height=12, width=12, count=1,
        dtype="float32", crs="EPSG:32638",
        transform=from_origin(500000, 1700000, 30, 30), nodata=-32768,
    ) as ds:
        ds.write(dem, 1)
        ds.set_band_unit(1, "m")

    monkeypatch.setattr(
        pipeline, "download_srtm_tiles",
        lambda bbox, cache, token=None: {
            "source_id": "nasa_srtm_gl1_v003", "product": "SRTMGL1.003",
            "tile_count": 1, "requested_bbox_wgs84": list(bbox),
            "tiles": [{"local_path": str(dem_path)}],
        },
    )
    def fake_mosaic(paths, output, **kwargs):
        shutil.copyfile(dem_path, output)
        return {
            "path": str(output), "crs": "EPSG:32638",
            "width": 12, "height": 12, "pixel_size_m": 30,
        }
    monkeypatch.setattr(pipeline, "build_projected_dem_mosaic", fake_mosaic)
    lon, lat = transform("EPSG:32638", "EPSG:4326", [500000 + 11 * 30 + 15], [1700000 - 6 * 30 - 15])
    result = pipeline.run_srtm_catchment_pipeline(
        analysis_bbox_wgs84=(48.0, 14.0, 48.1, 14.1),
        outlet_wgs84=(lon[0], lat[0]),
        target_crs="EPSG:32638",
        channel_threshold_km2=0.0002,
        output_dir=tmp_path / "out",
    )
    assert result["status"] == "AVAILABLE"
    assert result["hydrology"]["catchment_geojson"]["type"] in {"Polygon", "MultiPolygon"}
    assert result["operational_recommendation_allowed"] is False
    assert len(result["raster_outputs"]) == 6
    for path in result["raster_outputs"].values():
        with rasterio.open(path) as dataset:
            assert dataset.count == 1
            assert dataset.crs.to_string() == "EPSG:32638"
    with rasterio.open(result["raster_outputs"]["flow_direction_d8"]) as dataset:
        directions = dataset.read(1)
        assert dataset.nodata == 255
        assert np.any(directions == 0)  # 0 is a valid drainage outlet code.
