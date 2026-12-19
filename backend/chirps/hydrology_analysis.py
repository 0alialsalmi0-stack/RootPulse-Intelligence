"""Hydrologic terrain analysis using a conditioned DEM and single-flow D8 routing.

This implementation is a transparent screening workflow, not a calibrated
hydraulic flood model. It requires a projected metric DEM covering the whole
contributing catchment, not merely the farm parcel. Depression filling uses a
priority-flood parent tree; flats route through that acyclic tree. D8 routes
each cell to one receiver and therefore has known limitations on divergent
flow and broad flats.
"""
from __future__ import annotations

import heapq
import math
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.features import shapes
from rasterio.warp import transform, transform_geom
from shapely.geometry import shape, mapping


class HydrologyAnalysisError(ValueError):
    """Raised when a DEM or hydrologic analysis request is invalid."""


# TauDEM D8 codes: E, NE, N, NW, W, SW, S, SE.
_DIRECTIONS = (
    (0, 1, 1), (-1, 1, 2), (-1, 0, 3), (-1, -1, 4),
    (0, -1, 5), (1, -1, 6), (1, 0, 7), (1, 1, 8),
)


def _metric_pixel_size(dataset) -> tuple[float, float]:
    if dataset.crs is None or dataset.crs.is_geographic:
        raise HydrologyAnalysisError(
            "Hydrology requires a projected DEM with metric linear units; reproject before analysis."
        )
    if not math.isclose(dataset.transform.b, 0.0, abs_tol=1e-12) or not math.isclose(
        dataset.transform.d, 0.0, abs_tol=1e-12
    ):
        raise HydrologyAnalysisError("Rotated or sheared DEM grids are not supported.")
    try:
        _, factor = dataset.crs.linear_units_factor
        factor = float(factor)
    except (AttributeError, TypeError, ValueError) as exc:
        raise HydrologyAnalysisError("DEM CRS units cannot be converted to metres.") from exc
    if not math.isfinite(factor) or factor <= 0:
        raise HydrologyAnalysisError("DEM CRS units cannot be converted to metres.")
    x = abs(float(dataset.transform.a)) * factor
    y = abs(float(dataset.transform.e)) * factor
    if not all(math.isfinite(v) and v > 0 for v in (x, y)):
        raise HydrologyAnalysisError("DEM pixel dimensions are invalid.")
    return x, y


def _priority_flood(elevation: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fill enclosed depressions and return a deterministic acyclic outlet tree."""
    rows, cols = elevation.shape
    filled = elevation.astype(np.float64, copy=True)
    visited = np.zeros(valid.shape, dtype=bool)
    parent = np.full(valid.shape, -1, dtype=np.int64)
    rank = np.full(valid.shape, -1, dtype=np.int64)
    heap: list[tuple[float, int, int]] = []
    serial = 0

    # Valid cells touching the raster edge or a NoData edge are drainage outlets.
    for r in range(rows):
        for c in range(cols):
            if not valid[r, c]:
                continue
            edge = r == 0 or c == 0 or r == rows - 1 or c == cols - 1
            if not edge:
                edge = any(not valid[r + dr, c + dc]
                           for dr, dc, _ in _DIRECTIONS
                           if 0 <= r + dr < rows and 0 <= c + dc < cols)
            if edge:
                visited[r, c] = True
                heapq.heappush(heap, (float(filled[r, c]), serial, r * cols + c))
                serial += 1
    if not heap:
        raise HydrologyAnalysisError("No valid DEM drainage boundary cells were found.")

    order = 0
    while heap:
        level, _, index = heapq.heappop(heap)
        r, c = divmod(index, cols)
        rank[r, c] = order
        order += 1
        for dr, dc, _ in _DIRECTIONS:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < rows and 0 <= nc < cols) or not valid[nr, nc] or visited[nr, nc]:
                continue
            visited[nr, nc] = True
            parent[nr, nc] = index
            filled[nr, nc] = max(float(elevation[nr, nc]), level)
            heapq.heappush(heap, (float(filled[nr, nc]), serial, nr * cols + nc))
            serial += 1
    if np.any(valid & (rank < 0)):
        raise HydrologyAnalysisError("DEM contains valid cells disconnected from its drainage boundary.")
    return filled, parent, rank


def _route_d8(filled: np.ndarray, valid: np.ndarray, parent: np.ndarray,
              rank: np.ndarray, x_size: float, y_size: float):
    rows, cols = filled.shape
    direction = np.zeros(filled.shape, dtype=np.uint8)
    receiver = np.full(filled.shape, -1, dtype=np.int64)
    slope = np.full(filled.shape, np.nan, dtype=np.float64)
    for r, c in zip(*np.where(valid)):
        idx = r * cols + c
        # Boundary/NoData-adjacent seeds are open outlets and must not route
        # back into the raster; this prevents artificial boundary channel loops.
        if parent[r, c] < 0:
            continue
        best = None
        for dr, dc, code in _DIRECTIONS:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < rows and 0 <= nc < cols) or not valid[nr, nc]:
                continue
            nidx = nr * cols + nc
            # Strictly lower terrain prevents cycles; equal-height routing uses
            # the priority-flood parent tree below to resolve flats acyclically.
            drop = float(filled[r, c] - filled[nr, nc])
            if drop <= 1e-10:
                continue
            distance = math.hypot(dc * x_size, dr * y_size)
            gradient = drop / distance
            if best is None or gradient > best[0]:
                best = (gradient, nidx, code)
        if best is not None:
            slope[r, c], receiver[r, c], direction[r, c] = best
        else:
            p = int(parent[r, c])
            if p >= 0:
                pr, pc = divmod(p, cols)
                dr, dc = pr - r, pc - c
                code = next(code for rr, cc, code in _DIRECTIONS if (rr, cc) == (dr, dc))
                distance = math.hypot(dc * x_size, dr * y_size)
                slope[r, c] = max(0.0, float(filled[r, c] - filled[pr, pc])) / distance
                receiver[r, c], direction[r, c] = p, code
    return direction, receiver, slope


def _accumulate(valid: np.ndarray, receiver: np.ndarray, rank: np.ndarray, filled: np.ndarray) -> np.ndarray:
    rows, cols = valid.shape
    accumulation = np.zeros(valid.shape, dtype=np.float64)
    accumulation[valid] = 1.0
    # Every edge points to an earlier priority-flood discovery rank.
    cells = np.flatnonzero(valid)
    # Process higher elevations first; on flats, process later priority-flood
    # discoveries first because their parent was discovered earlier.
    order = cells[np.lexsort((-rank.ravel()[cells], -filled.ravel()[cells]))]
    flat_acc = accumulation.ravel()
    flat_receiver = receiver.ravel()
    for idx in order:
        target = int(flat_receiver[idx])
        if target >= 0:
            flat_acc[target] += flat_acc[idx]
    return accumulation


def _outlet_index(dataset, outlet_wgs84: tuple[float, float], valid: np.ndarray,
                  max_snap_distance_m: float) -> tuple[int, float]:
    if (not isinstance(outlet_wgs84, (tuple, list)) or len(outlet_wgs84) != 2
            or not all(math.isfinite(float(v)) for v in outlet_wgs84)):
        raise HydrologyAnalysisError("outlet_wgs84 must be (longitude, latitude).")
    lon, lat = map(float, outlet_wgs84)
    if not -180 <= lon <= 180 or not -90 <= lat <= 90:
        raise HydrologyAnalysisError("Outlet longitude/latitude is outside WGS84 bounds.")
    if (isinstance(max_snap_distance_m, bool)
            or not math.isfinite(float(max_snap_distance_m))
            or float(max_snap_distance_m) <= 0):
        raise HydrologyAnalysisError("max_snap_distance_m must be positive and finite.")
    xs, ys = transform("EPSG:4326", dataset.crs, [lon], [lat])
    outlet_x, outlet_y = float(xs[0]), float(ys[0])
    row, col = dataset.index(outlet_x, outlet_y)
    rows, cols = valid.shape
    candidates = []
    x_size, y_size = _metric_pixel_size(dataset)
    # Search far enough to honor the caller's metric snap limit at any
    # supported projected pixel size; the former fixed 20-cell window
    # silently truncated larger, otherwise-valid snap distances.
    row_radius = int(math.ceil(float(max_snap_distance_m) / y_size)) + 1
    col_radius = int(math.ceil(float(max_snap_distance_m) / x_size)) + 1
    row_start, row_stop = max(0, row - row_radius), min(rows, row + row_radius + 1)
    col_start, col_stop = max(0, col - col_radius), min(cols, col + col_radius + 1)
    try:
        _, unit_to_m = dataset.crs.linear_units_factor
        unit_to_m = float(unit_to_m)
    except (AttributeError, TypeError, ValueError) as exc:
        raise HydrologyAnalysisError("DEM CRS units cannot be converted to metres.") from exc
    for r in range(row_start, row_stop):
        for c in range(col_start, col_stop):
            if valid[r, c]:
                cell_x, cell_y = dataset.xy(r, c, offset="center")
                distance = math.hypot(
                    (float(cell_x) - outlet_x) * unit_to_m,
                    (float(cell_y) - outlet_y) * unit_to_m,
                )
                if distance <= float(max_snap_distance_m):
                    candidates.append((distance, r * cols + c))
    if not candidates:
        raise HydrologyAnalysisError("No valid DEM cell is available within max_snap_distance_m of the requested outlet.")
    distance, index = min(candidates)
    return index, distance


def _catchment_mask(outlet: int, receiver: np.ndarray, valid: np.ndarray) -> np.ndarray:
    rows, cols = valid.shape
    flat_receiver = receiver.ravel()
    source_cells = np.flatnonzero(valid.ravel() & (flat_receiver >= 0))
    targets = flat_receiver[source_cells]
    order = np.argsort(targets, kind="stable")
    sorted_targets = targets[order]
    sorted_sources = source_cells[order]
    counts = np.bincount(sorted_targets, minlength=rows * cols)
    offsets = np.empty(rows * cols + 1, dtype=np.int64)
    offsets[0] = 0
    np.cumsum(counts, out=offsets[1:])

    selected = np.zeros(rows * cols, dtype=bool)
    queue = deque([outlet])
    selected[outlet] = True
    while queue:
        current = queue.popleft()
        for position in range(int(offsets[current]), int(offsets[current + 1])):
            source = int(sorted_sources[position])
            if not selected[source]:
                selected[source] = True
                queue.append(source)
    return selected.reshape(valid.shape)


def _stream_network_geojson(channel: np.ndarray, receiver: np.ndarray, transform_affine) -> dict:
    """Vectorize D8 channel paths into directed LineString segments."""
    from shapely.geometry import LineString, mapping

    rows, cols = channel.shape
    upstream_channel_count = np.zeros(channel.shape, dtype=np.uint8)
    for idx in np.flatnonzero(channel.ravel()):
        target = int(receiver.ravel()[idx])
        if target >= 0:
            tr, tc = divmod(target, cols)
            if channel[tr, tc]:
                upstream_channel_count[tr, tc] += 1

    starts = [
        int(idx) for idx in np.flatnonzero(channel.ravel())
        if upstream_channel_count.ravel()[idx] != 1
    ]
    visited_edges: set[tuple[int, int]] = set()
    features = []
    for start in starts:
        current = start
        path = []
        while True:
            r, col = divmod(current, cols)
            x, y = transform_affine * (col + 0.5, r + 0.5)
            path.append((x, y))
            target = int(receiver.ravel()[current])
            if target < 0:
                break
            tr, tc = divmod(target, cols)
            if not channel[tr, tc]:
                break
            edge = (current, target)
            if edge in visited_edges:
                break
            visited_edges.add(edge)
            if upstream_channel_count[tr, tc] != 1:
                # The junction starts the next segment; include it in this one.
                x2, y2 = transform_affine * (tc + 0.5, tr + 0.5)
                path.append((x2, y2))
                break
            current = target
        if len(path) >= 2:
            line = LineString(path)
            if line.is_valid and line.length > 0:
                features.append({
                    "type": "Feature",
                    "properties": {"segment_id": len(features) + 1},
                    "geometry": mapping(line),
                })
    return {"type": "FeatureCollection", "features": features}


def analyze_hydrology_dem(
    dem_path: str | Path,
    *,
    channel_threshold_km2: float,
    outlet_wgs84: tuple[float, float] | None = None,
    max_snap_distance_m: float = 300.0,
    max_cells: int = 1_500_000,
) -> dict[str, Any]:
    """Derive D8 direction, contributing area, channel mask and optional basin.

    channel_threshold_km2 is a declared analyst parameter, never an inferred
    universal channel-initiation threshold. An outlet is required for a named
    catchment polygon; without one, only whole-DEM drainage diagnostics are
    returned.
    """
    if isinstance(channel_threshold_km2, bool) or not math.isfinite(float(channel_threshold_km2)) or channel_threshold_km2 <= 0:
        raise HydrologyAnalysisError("channel_threshold_km2 must be a positive finite number.")
    if isinstance(max_snap_distance_m, bool) or not math.isfinite(float(max_snap_distance_m)) or max_snap_distance_m <= 0:
        raise HydrologyAnalysisError("max_snap_distance_m must be positive and finite.")
    with rasterio.open(dem_path) as ds:
        if ds.count < 1 or ds.width * ds.height > max_cells:
            raise HydrologyAnalysisError(f"DEM must contain between 1 and {max_cells} cells.")
        x_size, y_size = _metric_pixel_size(ds)
        data = ds.read(1, masked=True)
        elevation = np.asarray(data.astype(np.float64).filled(np.nan), dtype=np.float64)
        valid = ~np.ma.getmaskarray(data) & np.isfinite(elevation)
        if int(valid.sum()) < 9:
            raise HydrologyAnalysisError("At least nine valid DEM cells are required.")
        if ds.nodata is None and not np.ma.getmaskarray(data).any():
            # NoData-free data are allowed only when the full rectangular extent
            # is intentional; edge cells become outlets.
            pass
        filled, parent, rank = _priority_flood(elevation, valid)
        direction, receiver, slope = _route_d8(filled, valid, parent, rank, x_size, y_size)
        accumulation = _accumulate(valid, receiver, rank, filled)
        pixel_area = x_size * y_size
        contributing_area_km2 = accumulation * pixel_area / 1_000_000.0
        channel = valid & (contributing_area_km2 >= float(channel_threshold_km2))
        stream_network = _stream_network_geojson(channel, receiver, ds.transform)
        basin_geojson = None
        outlet_result = None
        if outlet_wgs84 is not None:
            outlet, snap_distance = _outlet_index(ds, outlet_wgs84, valid, float(max_snap_distance_m))
            basin = _catchment_mask(outlet, receiver, valid)
            geometries = [
                shape(geom) for geom, value in shapes(
                    basin.astype(np.uint8), mask=basin, transform=ds.transform
                ) if value == 1
            ]
            if not geometries:
                raise HydrologyAnalysisError("The selected outlet has no delineable upstream catchment.")
            from shapely.ops import unary_union
            polygon = unary_union(geometries)
            basin_geojson = transform_geom(ds.crs, "EPSG:4326", mapping(polygon), precision=7)
            rr, cc = divmod(outlet, ds.width)
            snapped_x, snapped_y = ds.xy(rr, cc)
            snapped_lon, snapped_lat = transform(ds.crs, "EPSG:4326", [snapped_x], [snapped_y])
            outlet_result = {
                "requested_wgs84": [float(outlet_wgs84[0]), float(outlet_wgs84[1])],
                "snapped_cell_center_wgs84": [float(snapped_lon[0]), float(snapped_lat[0])],
                "snap_distance_m": snap_distance,
                "contributing_cell_count": int(basin.sum()),
                "contributing_area_km2": float(basin.sum() * pixel_area / 1_000_000.0),
            }
        return {
            "status": "AVAILABLE",
            "method": "D8_SINGLE_FLOW_PRIORITY_FLOOD_FLAT_PARENT",
            "source": {
                "dataset": "caller_supplied_georeferenced_DEM",
                "crs": ds.crs.to_string(),
                "transform": list(ds.transform)[:6],
                "width": ds.width,
                "height": ds.height,
                "pixel_size_m": {"x": x_size, "y": y_size},
                "valid_cell_count": int(valid.sum()),
                "nodata_cell_count": int(valid.size - valid.sum()),
            },
            "conditioning": {
                "method": "priority_flood_minimum_spill_elevation",
                "depression_filling_applied": True,
                "flat_routing": "acyclic_priority_flood_parent_fallback",
                "boundary_and_nodata_edges_are_outlets": True,
            },
            "flow_direction": {
                "encoding": {"1": "E", "2": "NE", "3": "N", "4": "NW",
                             "5": "W", "6": "SW", "7": "S", "8": "SE", "0": "OUTLET_OR_NODATA"},
                "valid_direction_cell_count": int(np.count_nonzero(direction)),
                "outlet_cell_count": int(np.count_nonzero(valid & (receiver < 0))),
            },
            "flow_accumulation": {
                "unit": "upstream_cell_count_including_self",
                "maximum_cell_count": int(np.max(accumulation[valid])),
                "maximum_contributing_area_km2": float(np.max(contributing_area_km2[valid])),
                "channel_threshold_km2": float(channel_threshold_km2),
                "channel_cell_count": int(channel.sum()),
            },
            "stream_network_geojson": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": feature["properties"],
                        "geometry": transform_geom(ds.crs, "EPSG:4326", feature["geometry"], precision=7),
                    }
                    for feature in stream_network["features"]
                ],
            },
            "vector_crs": "EPSG:4326",
            "stream_segment_count": len(stream_network["features"]),
            "outlet": outlet_result,
            "catchment_geojson": basin_geojson,
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
            "operational_recommendation_allowed": False,
            "limitations": [
                "D8 is a single-receiver approximation and cannot represent divergent hillslope flow.",
                "DEM voids, culverts, bridges, levees, channels and artificial drainage can alter connectivity.",
                "A threshold area is an analyst parameter; no universal channel-initiation threshold is assumed.",
                "A DEM-derived catchment is topographic, not a calibrated hydraulic flood extent.",
                "Flash-flood hazard additionally requires sub-daily rainfall intensity, infiltration/losses, channel geometry, roughness, routing and local validation.",
            ],
            # Arrays are intentionally not embedded in JSON; callers should persist
            # GeoTIFF derivatives as files with the original grid metadata.
            "_arrays": {
                "filled_elevation": filled,
                "flow_direction": direction,
                "flow_accumulation_cells": accumulation,
                "contributing_area_km2": contributing_area_km2,
                "channel_mask": channel.astype(np.uint8),
                "slope_drop_per_m": slope,
            },
        }
