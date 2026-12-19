from __future__ import annotations

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import shape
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
    assert result["vector_crs"] == "EPSG:4326"
    west, south, east, north = shape(result["catchment_geojson"]).bounds
    assert -180 <= west < east <= 180
    assert -90 <= south < north <= 90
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



def test_d8_plane_matches_analytic_eastward_flow_reference(tmp_path):
    rows, cols = np.mgrid[0:15, 0:15]
    dem = 500 + rows * 0.1 + (14 - cols) * 2.0
    path = write_projected_dem(tmp_path, dem)
    from hydrology_analysis import _priority_flood, _route_d8, _accumulate
    with rasterio.open(path) as dataset:
        source = dataset.read(1, masked=True)
        elevation = np.asarray(source.astype(np.float64).filled(np.nan))
        valid = ~np.ma.getmaskarray(source) & np.isfinite(elevation)
        filled, parent, rank = _priority_flood(elevation, valid)
        direction, receiver, _ = _route_d8(filled, valid, parent, rank, 30, 30)
        accumulation = _accumulate(valid, receiver, rank, filled)
    # Eastward drop (2 m per 30 m) dominates the 0.1 m north/south gradient.
    assert np.all(direction[1:-1, 1:-1] == 1)
    assert np.all(accumulation[1:-1, -1] == 14)


def test_flow_accumulation_conserves_all_valid_cells_at_outlets(tmp_path):
    path = write_projected_dem(tmp_path, np.full((12, 12), 100.0))
    from hydrology_analysis import _priority_flood, _route_d8, _accumulate
    with rasterio.open(path) as dataset:
        source = dataset.read(1, masked=True)
        elevation = np.asarray(source.astype(np.float64).filled(np.nan))
        valid = ~np.ma.getmaskarray(source) & np.isfinite(elevation)
        filled, parent, rank = _priority_flood(elevation, valid)
        _, receiver, _ = _route_d8(filled, valid, parent, rank, 30, 30)
        accumulation = _accumulate(valid, receiver, rank, filled)
    outlets = valid & (receiver < 0)
    assert accumulation[outlets].sum() == pytest.approx(valid.sum())

def test_outlet_snap_honors_metric_radius_beyond_twenty_cells_and_uses_cell_center(tmp_path):
    path = tmp_path / "sparse_hydrology_dem.tif"
    values = np.full((80, 80), -9999.0, dtype="float32")
    values[40, 40] = 100.0
    with rasterio.open(
        path, "w", driver="GTiff", height=80, width=80, count=1,
        dtype="float32", crs="EPSG:32638",
        transform=from_origin(500000, 1700000, 30, 30), nodata=-9999,
    ) as ds:
        ds.write(values, 1)
        ds.set_band_unit(1, "m")
    # Requested point is 885 m from the center of the only valid cell.
    lon, lat = transform("EPSG:32638", "EPSG:4326", [500330], [1700000 - 40 * 30 - 15])
    from hydrology_analysis import _outlet_index
    with rasterio.open(path) as dataset:
        source = dataset.read(1, masked=True)
        valid = ~np.ma.getmaskarray(source) & np.isfinite(np.asarray(source.filled(np.nan)))
        index, distance = _outlet_index(dataset, (lon[0], lat[0]), valid, 900.0)
    assert index == 40 * 80 + 40
    assert distance == pytest.approx(885.0, abs=0.05)

def test_outlet_snap_rejects_non_positive_or_non_finite_distance(tmp_path):
    path = write_projected_dem(tmp_path, np.full((8, 8), 100.0))
    from hydrology_analysis import _outlet_index
    lon, lat = transform("EPSG:32638", "EPSG:4326", [500120], [1699880])
    with rasterio.open(path) as dataset:
        valid = np.ones((8, 8), dtype=bool)
        with pytest.raises(HydrologyAnalysisError, match="positive and finite"):
            _outlet_index(dataset, (lon[0], lat[0]), valid, 0)

