from __future__ import annotations

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform

from hydrology_analysis import HydrologyAnalysisError, analyze_hydrology_dem


def write_projected_dem(tmp_path, values):
    path = tmp_path / "hydrology_dem.tif"
    with rasterio.open(
        path, "w", driver="GTiff", height=values.shape[0],
        width=values.shape[1], count=1, dtype="float32",
        crs="EPSG:32638", transform=from_origin(500000, 1700000, 30, 30),
        nodata=-9999,
    ) as ds:
        ds.write(values.astype("float32"), 1)
        ds.set_band_unit(1, "m")
    return path


def test_d8_accumulation_channels_and_outlet_catchment(tmp_path):
    # A monotonic east-descending plane gives an unambiguous D8 direction.
    rows, cols = np.mgrid[0:15, 0:15]
    dem = 500 + rows * 0.1 + (14 - cols) * 2.0
    path = write_projected_dem(tmp_path, dem)
    lon, lat = transform("EPSG:32638", "EPSG:4326", [500000 + 14 * 30 + 15], [1700000 - 7 * 30 - 15])
    result = analyze_hydrology_dem(
        path, channel_threshold_km2=0.0005,
        outlet_wgs84=(lon[0], lat[0]), max_snap_distance_m=100,
    )
    assert result["status"] == "AVAILABLE"
    assert result["method"].startswith("D8_")
    assert result["flow_direction"]["valid_direction_cell_count"] > 0
    assert result["flow_accumulation"]["maximum_cell_count"] > 1
    assert result["flow_accumulation"]["channel_cell_count"] > 0
    assert result["stream_network_geojson"]["type"] == "FeatureCollection"
    assert result["stream_segment_count"] == len(result["stream_network_geojson"]["features"])
    assert result["outlet"]["contributing_cell_count"] >= 1
    assert result["catchment_geojson"]["type"] in {"Polygon", "MultiPolygon"}
    assert result["evidence_class"] == "REMOTE_SENSING_ESTIMATE"
    assert result["operational_recommendation_allowed"] is False
    assert "_arrays" in result


def test_priority_flood_flat_dem_routes_without_cycles(tmp_path):
    path = write_projected_dem(tmp_path, np.full((10, 10), 100.0))
    result = analyze_hydrology_dem(path, channel_threshold_km2=0.001)
    assert result["flow_direction"]["valid_direction_cell_count"] > 0
    assert result["flow_direction"]["outlet_cell_count"] > 0
    assert result["flow_accumulation"]["maximum_cell_count"] >= 1


def test_rejects_geographic_dem_for_metric_area(tmp_path):
    path = tmp_path / "geographic.tif"
    with rasterio.open(
        path, "w", driver="GTiff", height=10, width=10, count=1,
        dtype="float32", crs="EPSG:4326",
        transform=from_origin(48, 15, 0.0003, 0.0003), nodata=-9999,
    ) as ds:
        ds.write(np.full((10, 10), 100.0, dtype="float32"), 1)
        ds.set_band_unit(1, "m")
    with pytest.raises(HydrologyAnalysisError, match="projected DEM"):
        analyze_hydrology_dem(path, channel_threshold_km2=0.1)


def test_rejects_invalid_channel_threshold(tmp_path):
    path = write_projected_dem(tmp_path, np.ones((10, 10)))
    with pytest.raises(HydrologyAnalysisError, match="positive finite"):
        analyze_hydrology_dem(path, channel_threshold_km2=0)
