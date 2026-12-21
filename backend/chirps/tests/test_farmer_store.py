import pytest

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


def test_valid_wgs84_polygon_is_preserved():
    assert validate_plot_geojson(VALID_POLYGON) == VALID_POLYGON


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
