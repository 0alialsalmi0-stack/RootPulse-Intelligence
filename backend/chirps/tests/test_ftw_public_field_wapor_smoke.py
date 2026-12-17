import pytest
from shapely import wkb
from shapely.geometry import Point, Polygon

from ftw_public_field_wapor_smoke import _is_cambodia_bbox, _parse_polygon_wkb


def _valid_polygon():
    return Polygon([
        (104.0, 12.0),
        (104.001, 12.0),
        (104.001, 12.001),
        (104.0, 12.001),
        (104.0, 12.0),
    ])


def test_parse_polygon_wkb_accepts_valid_polygon():
    polygon = _valid_polygon()
    assert _parse_polygon_wkb(wkb.dumps(polygon)).equals(polygon)


def test_parse_polygon_wkb_accepts_memoryview():
    assert _parse_polygon_wkb(memoryview(wkb.dumps(_valid_polygon()))).is_valid


def test_parse_polygon_wkb_rejects_non_binary():
    with pytest.raises(ValueError, match="binary WKB"):
        _parse_polygon_wkb({"type": "Polygon", "coordinates": []})


def test_parse_polygon_wkb_rejects_point_geometry():
    with pytest.raises(ValueError, match="Polygon or MultiPolygon"):
        _parse_polygon_wkb(wkb.dumps(Point(104.0, 12.0)))


def test_parse_polygon_wkb_rejects_invalid_topology():
    invalid = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    with pytest.raises(ValueError, match="invalid"):
        _parse_polygon_wkb(wkb.dumps(invalid))


def test_cambodia_bbox_filter():
    assert _is_cambodia_bbox((104.0, 12.0, 104.01, 12.01))
    assert not _is_cambodia_bbox((49.0, 14.0, 49.1, 14.1))
