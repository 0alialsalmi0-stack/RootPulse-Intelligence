
import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from processor import (
    ChirpsProcessingError,
    extract_raster,
    load_geometry,
    safe_raster_path,
)


def create_raster(path, values):
    data = np.array(values, dtype="float32")

    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(48.0, 16.0, 0.05, 0.05),
        nodata=-9999.0,
    ) as dataset:
        dataset.write(data, 1)


def test_point_extraction(tmp_path):
    raster = tmp_path / "rain.tif"
    create_raster(raster, [[2.5, 4.0], [1.0, 3.0]])

    geometry = {
        "type": "Point",
        "coordinates": [48.025, 15.975],
    }

    result = extract_raster(raster, geometry)

    assert result["pixel_count"] == 1
    assert result["valid_pixel_count"] == 1
    assert result["precipitation_mean_mm"] == pytest.approx(2.5)
    assert result["precipitation_max_mm"] == pytest.approx(2.5)
    assert result["sampling_method"] == "containing_pixel"


def test_polygon_extraction(tmp_path):
    raster = tmp_path / "rain.tif"
    create_raster(raster, [[2.0, 4.0], [6.0, 8.0]])

    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [48.0, 15.9],
            [48.1, 15.9],
            [48.1, 16.0],
            [48.0, 16.0],
            [48.0, 15.9],
        ]],
    }

    result = extract_raster(raster, geometry)

    assert result["pixel_count"] == 4
    assert result["valid_pixel_count"] == 4
    assert result["precipitation_mean_mm"] == pytest.approx(5.0)
    assert result["precipitation_max_mm"] == pytest.approx(8.0)
    assert result["spatial_aggregation"] == (
        "unweighted_mean_of_valid_pixel_centers"
    )
    assert result["sampling_method"] == (
        "pixel_centers_inside_polygon"
    )


def test_nodata_returns_null_statistics(tmp_path):
    raster = tmp_path / "nodata.tif"
    create_raster(raster, [[-9999.0, -9999.0]])

    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [48.0, 15.95],
            [48.1, 15.95],
            [48.1, 16.0],
            [48.0, 16.0],
            [48.0, 15.95],
        ]],
    }

    result = extract_raster(raster, geometry)

    assert result["pixel_count"] == 2
    assert result["valid_pixel_count"] == 0
    assert result["precipitation_mean_mm"] is None
    assert result["precipitation_max_mm"] is None


def test_point_nodata_returns_null(tmp_path):
    raster = tmp_path / "nodata_point.tif"
    create_raster(raster, [[-9999.0]])

    geometry = {
        "type": "Point",
        "coordinates": [48.025, 15.975],
    }

    result = extract_raster(raster, geometry)

    assert result["pixel_count"] == 1
    assert result["valid_pixel_count"] == 0
    assert result["precipitation_mean_mm"] is None
    assert result["precipitation_max_mm"] is None


def test_negative_precipitation_is_rejected(tmp_path):
    raster = tmp_path / "negative.tif"
    create_raster(raster, [[-2.0]])

    geometry = {
        "type": "Point",
        "coordinates": [48.025, 15.975],
    }

    with pytest.raises(ChirpsProcessingError):
        extract_raster(raster, geometry)


def test_negative_precipitation_inside_polygon_is_rejected(tmp_path):
    raster = tmp_path / "negative_polygon.tif"
    create_raster(raster, [[2.0, -1.0]])

    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [48.0, 15.95],
            [48.1, 15.95],
            [48.1, 16.0],
            [48.0, 16.0],
            [48.0, 15.95],
        ]],
    }

    with pytest.raises(ChirpsProcessingError):
        extract_raster(raster, geometry)


def test_path_traversal_is_rejected(tmp_path):
    root = tmp_path / "data"
    root.mkdir()

    with pytest.raises(ChirpsProcessingError):
        safe_raster_path(root, "../outside.tif")


def test_valid_relative_raster_path(tmp_path):
    root = tmp_path / "data"
    root.mkdir()

    raster = root / "rain.tif"
    create_raster(raster, [[1.0]])

    resolved = safe_raster_path(root, "rain.tif")

    assert resolved == raster.resolve()


def test_geojson_geometry_validation(tmp_path):
    geojson = tmp_path / "plot.geojson"
    geojson.write_text(
        json.dumps({
            "type": "Point",
            "coordinates": [48.5, 15.5],
        }),
        encoding="utf-8",
    )

    geometry = load_geometry(geojson)

    assert geometry["type"] == "Point"


def test_geojson_rejects_unsupported_geometry(tmp_path):
    geojson = tmp_path / "line.geojson"
    geojson.write_text(
        json.dumps({
            "type": "LineString",
            "coordinates": [[48.0, 15.0], [48.1, 15.1]],
        }),
        encoding="utf-8",
    )

    with pytest.raises(ChirpsProcessingError):
        load_geometry(geojson)


def test_geojson_rejects_coordinates_outside_wgs84(tmp_path):
    geojson = tmp_path / "invalid.geojson"
    geojson.write_text(
        json.dumps({
            "type": "Point",
            "coordinates": [220.0, 15.0],
        }),
        encoding="utf-8",
    )

    with pytest.raises(ChirpsProcessingError):
        load_geometry(geojson)
