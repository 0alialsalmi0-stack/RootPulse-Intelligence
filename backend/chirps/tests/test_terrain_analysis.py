from __future__ import annotations

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terrain_analysis import TerrainAnalysisError, analyze_dem_polygon


SOURCE = {
    "source_id": "nasa_srtm_gl1_v003",
    "dataset": "NASA SRTM Global 1 arc-second",
    "version": "003",
    "citation": "NASA SRTMGL1 V003 DOI 10.5067/MEaSUREs/SRTM/SRTMGL1.003",
    "vertical_datum": "EGM96 geoid",
    "license_or_terms": "NASA open data; retain dataset attribution",
}

GEOMETRY = {
    "type": "Polygon",
    "coordinates": [[
        [48.0001, 14.9999],
        [48.0029, 14.9999],
        [48.0029, 14.9970],
        [48.0001, 14.9970],
        [48.0001, 14.9999],
    ]],
}


def write_dem(tmp_path, data, *, units="m", crs="EPSG:4326"):
    path = tmp_path / "dem.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs=crs,
        transform=from_origin(48.0, 15.0, 0.00027, 0.00027),
        nodata=-9999,
    ) as dst:
        dst.write(data.astype("float32"), 1)
        dst.set_band_unit(1, units)
    return path


def test_dem_polygon_returns_traceable_elevation_and_slope(tmp_path):
    rows, cols = np.mgrid[0:12, 0:12]
    data = 100 + cols * 3 + rows * 4
    path = write_dem(tmp_path, data)
    result = analyze_dem_polygon(path, GEOMETRY, SOURCE)
    assert result["status"] in {"AVAILABLE", "PARTIAL"}
    assert result["source"]["source_id"] == "nasa_srtm_gl1_v003"
    assert result["evidence_class"] == "REMOTE_SENSING_ESTIMATE"
    assert result["elevation_m"]["maximum"] > result["elevation_m"]["minimum"]
    assert result["slope_degrees"]["median"] > 0
    assert result["terrain_interpretation"]["flash_flood_risk_assessed"] is False
    assert result["operational_recommendation_allowed"] is False


def test_dem_rejects_missing_vertical_units(tmp_path):
    path = write_dem(tmp_path, np.full((12, 12), 100.0), units="unknown")
    with pytest.raises(TerrainAnalysisError, match="vertical units"):
        analyze_dem_polygon(path, GEOMETRY, SOURCE)


def test_dem_rejects_missing_source_citation(tmp_path):
    path = write_dem(tmp_path, np.full((12, 12), 100.0))
    source = dict(SOURCE)
    source["citation"] = ""
    with pytest.raises(TerrainAnalysisError):
        analyze_dem_polygon(path, GEOMETRY, source)


def test_dem_rejects_point_geometry(tmp_path):
    path = write_dem(tmp_path, np.full((12, 12), 100.0))
    with pytest.raises(TerrainAnalysisError, match="Polygon or MultiPolygon"):
        analyze_dem_polygon(
            path,
            {"type": "Point", "coordinates": [48.0005, 14.9995]},
            SOURCE,
        )


def test_dem_returns_insufficient_support_for_tiny_polygon(tmp_path):
    path = write_dem(tmp_path, np.full((12, 12), 100.0))
    tiny = {
        "type": "Polygon",
        "coordinates": [[
            [48.0002, 14.9998],
            [48.00021, 14.9998],
            [48.00021, 14.99979],
            [48.0002, 14.99979],
            [48.0002, 14.9998],
        ]],
    }
    result = analyze_dem_polygon(path, tiny, SOURCE)
    assert result["status"] == "INSUFFICIENT_SPATIAL_SUPPORT"
    assert result["operational_recommendation_allowed"] is False


def test_dem_marks_polygon_partly_outside_raster_as_partial(tmp_path):
    rows, cols = np.mgrid[0:12, 0:12]
    data = 100 + cols * 3 + rows * 4
    path = write_dem(tmp_path, data)
    partial_geometry = {
        "type": "Polygon",
        "coordinates": [[
            [47.9990, 14.9999],
            [48.0029, 14.9999],
            [48.0029, 14.9970],
            [47.9990, 14.9970],
            [47.9990, 14.9999],
        ]],
    }
    result = analyze_dem_polygon(path, partial_geometry, SOURCE)
    assert result["status"] == "PARTIAL"
    assert result["geometry_coverage_fraction"] < 0.99
    assert result["valid_pixel_fraction"] >= 0.8
