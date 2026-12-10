"""Server-side GeoJSON validation for incoming farm plots.

This validates topology and WGS84 bounds only. It does not derive parcel area
from degrees or persist personal/farm records.
"""
from __future__ import annotations

from shapely.geometry import shape


def validate_plot_geometry(geometry: dict) -> dict:
    if not isinstance(geometry, dict):
        raise ValueError("geometry must be a GeoJSON Polygon or MultiPolygon.")
    if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Only Polygon and MultiPolygon geometries are supported.")
    try:
        polygon = shape(geometry)
    except Exception as exc:
        raise ValueError("GeoJSON geometry is malformed.") from exc
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ValueError("GeoJSON geometry must be non-empty, valid and non-self-intersecting.")
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    if min_lon < -180 or max_lon > 180 or min_lat < -90 or max_lat > 90:
        raise ValueError("GeoJSON coordinates must use WGS84 longitude/latitude.")
    return {
        "geometry_type": geometry["type"],
        "bbox_wgs84": [
            round(float(min_lon), 8),
            round(float(min_lat), 8),
            round(float(max_lon), 8),
            round(float(max_lat), 8),
        ],
        "geometry_valid": True,
        "area_source": "USER_PROVIDED_NOT_GEODESICALLY_VERIFIED",
        "note": (
            "Polygon topology and WGS84 bounds were checked. The supplied "
            "hectare area was not independently derived from the geometry."
        ),
    }
