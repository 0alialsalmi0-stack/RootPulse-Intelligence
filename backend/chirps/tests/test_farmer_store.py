import pytest

import farmer_store
from farmer_store import validate_plot_geojson


VALID_POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [44.0, 15.0],
        [44.01, 15.0],
        [44.01, 15.01],
        [44.0, 15.01],
        [44.0, 15.0],
    ]],
}


def test_count_due_refresh_targets_is_read_only_and_uses_interval(monkeypatch):
    class FakeCursor:
        def fetchone(self):
            return {"eligible_due_count": 4}

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params):
            assert "COUNT(*)" in query
            assert "NOT EXISTS" in query
            assert "INSERT " not in query.upper()
            assert "UPDATE " not in query.upper()
            assert "DELETE " not in query.upper()
            assert params == (24,)
            return FakeCursor()

    monkeypatch.setattr(farmer_store, "_connect", lambda: FakeConnection())
    assert farmer_store.count_due_evidence_refresh_targets(
        min_interval_hours=24
    ) == 4


def test_count_due_refresh_targets_rejects_invalid_interval():
    with pytest.raises(ValueError, match="1 to 168"):
        farmer_store.count_due_evidence_refresh_targets(min_interval_hours=0)


def test_valid_wgs84_polygon_is_preserved():
    assert validate_plot_geojson(VALID_POLYGON) == VALID_POLYGON

def test_valid_wgs84_polygon_preserves_rootpulse_vertex_provenance():
    geometry = {
        **VALID_POLYGON,
        "rootpulse_provenance": {
            "schema_version": 1,
            "vertices": [
                {
                    "vertex_index": index,
                    "source": source,
                    "method": method,
                    "captured_at_epoch_ms": 1_800_000_000_000 + index,
                    "gps_accuracy_m": accuracy,
                }
                for index, (source, method, accuracy) in enumerate([
                    ("GPS_WALK", "GPS_TRACE", 4.5),
                    ("MAP_DRAWN", "TOUCH_MAP", None),
                    ("MANUAL_COORDINATES", "MANUAL_INPUT", None),
                    ("MAP_DRAGGED", "DRAG_VERTEX", None),
                ])
            ],
        },
    }
    preserved = validate_plot_geojson(geometry)
    assert preserved == geometry
    assert [item["source"] for item in preserved["rootpulse_provenance"]["vertices"]] == [
        "GPS_WALK", "MAP_DRAWN", "MANUAL_COORDINATES", "MAP_DRAGGED"
    ]


@pytest.mark.parametrize(
    "geometry",
    [
        {"type": "Point", "coordinates": [44.0, 15.0]},
        {"type": "Polygon", "coordinates": []},
        {
            "type": "Polygon",
            "coordinates": [[
                [44.0, 15.0],
                [44.01, 15.01],
                [44.0, 15.01],
                [44.01, 15.0],
                [44.0, 15.0],
            ]],
        },
        {
            "type": "Polygon",
            "coordinates": [[
                [181.0, 15.0],
                [181.01, 15.0],
                [181.01, 15.01],
                [181.0, 15.01],
                [181.0, 15.0],
            ]],
        },
    ],
)
def test_invalid_plot_geometry_is_rejected(geometry):
    with pytest.raises(ValueError):
        validate_plot_geojson(geometry)


def test_non_finite_geojson_values_are_rejected():
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [44.0, 15.0],
            [44.01, 15.0],
            [44.01, float("nan")],
            [44.0, 15.01],
            [44.0, 15.0],
        ]],
    }
    with pytest.raises(ValueError, match="finite"):
        validate_plot_geojson(geometry)


def test_oversized_geojson_is_rejected():
    geometry = {
        "type": "Polygon",
        "coordinates": [[
            [44.0, 15.0],
            [44.01, 15.0],
            [44.01, 15.01],
            [44.0, 15.01],
            [44.0, 15.0],
        ]],
        "metadata": "x" * 1_000_001,
    }
    with pytest.raises(ValueError, match="1 MB"):
        validate_plot_geojson(geometry)
