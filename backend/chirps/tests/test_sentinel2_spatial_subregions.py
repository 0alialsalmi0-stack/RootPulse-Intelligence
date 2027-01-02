import numpy as np
import pytest

from sentinel2_spatial_subregions import (
    Sentinel2SubregionError,
    summarize_equal_grid_subregions,
)


def test_builds_four_equal_grid_blocks_without_interpolating_or_making_compass_claims():
    ndvi = np.array([
        [0.10, 0.20, 0.70, 0.80],
        [0.12, 0.22, 0.72, 0.82],
        [0.14, 0.24, 0.74, 0.84],
        [0.16, 0.26, 0.76, 0.86],
    ])
    ndmi = ndvi - 0.05
    valid = np.ones((4, 4), dtype=bool)

    result = summarize_equal_grid_subregions(
        ndvi, ndmi, valid, minimum_valid_pixels=4
    )

    assert result["status"] == "SUBREGION_SCREENING_AVAILABLE"
    assert result["layout"] == "EQUAL_PIXEL_GRID_2X2"
    assert result["orientation"] == "PROJECTED_RASTER_ROW_COLUMN_NOT_COMPASS"
    assert [row["grid_cell_id"] for row in result["subregions"]] == [
        "R1C1", "R1C2", "R2C1", "R2C2"
    ]
    assert [row["ndvi_median"] for row in result["subregions"]] == pytest.approx(
        [0.16, 0.76, 0.20, 0.80]
    )
    assert all(row["status"] == "USABLE_SUBREGION_INDICATORS" for row in result["subregions"])
    assert all(row["valid_pixel_count"] == 4 for row in result["subregions"])
    assert result["evidence_class"] == "DERIVED_PRODUCT"
    assert result["interpolation_performed"] is False
    assert result["root_zone_moisture_inferred"] is False
    assert result["crop_stress_diagnosis"] is False
    assert result["irrigation_recommendation_allowed"] is False


def test_masks_pixels_outside_aoi_and_reports_sparse_subregions_as_not_assessed():
    ndvi = np.full((4, 4), 0.5)
    ndmi = np.full((4, 4), 0.2)
    inside = np.array([
        [1, 1, 0, 0],
        [1, 1, 0, 0],
        [1, 0, 0, 0],
        [0, 0, 0, 0],
    ], dtype=bool)
    valid = np.ones((4, 4), dtype=bool)

    result = summarize_equal_grid_subregions(
        ndvi, ndmi, valid, inside_mask=inside, minimum_valid_pixels=2
    )

    assert result["usable_subregion_count"] == 1
    assert result["subregions"][0]["aoi_pixel_count"] == 4
    assert result["subregions"][0]["valid_pixel_count"] == 4
    assert result["subregions"][0]["valid_pixel_fraction"] == 1.0
    assert result["subregions"][1]["aoi_pixel_count"] == 0
    assert result["subregions"][1]["status"] == "INSUFFICIENT_VALID_PIXELS"
    assert result["subregions"][1]["ndvi_median"] is None
    assert result["subregions"][2]["valid_pixel_count"] == 1
    assert result["subregions"][2]["ndmi_median"] is None


def test_invalid_or_non_finite_index_values_are_excluded_not_clamped():
    ndvi = np.array([
        [0.1, 0.2, 1.4, 0.3],
        [0.1, np.nan, 0.4, 0.3],
        [0.2, 0.3, 0.4, 0.5],
        [0.2, 0.3, 0.4, np.inf],
    ])
    ndmi = np.full((4, 4), 0.2)
    valid = np.ones((4, 4), dtype=bool)

    result = summarize_equal_grid_subregions(
        ndvi, ndmi, valid, minimum_valid_pixels=1
    )

    counts = {row["grid_cell_id"]: row["valid_pixel_count"] for row in result["subregions"]}
    assert counts == {"R1C1": 3, "R1C2": 3, "R2C1": 4, "R2C2": 3}
    assert result["interpolation_performed"] is False


def test_rejects_mismatched_shapes_and_invalid_thresholds():
    ndvi = np.ones((2, 2))
    ndmi = np.ones((2, 3))
    valid = np.ones((2, 2), dtype=bool)

    with pytest.raises(Sentinel2SubregionError, match="same two-dimensional grid"):
        summarize_equal_grid_subregions(ndvi, ndmi, valid)

    with pytest.raises(Sentinel2SubregionError, match="positive integer"):
        summarize_equal_grid_subregions(ndvi, ndvi, valid, minimum_valid_pixels=0)

    with pytest.raises(Sentinel2SubregionError, match="Inside-AOI mask"):
        summarize_equal_grid_subregions(
            ndvi, ndvi, valid, inside_mask=np.ones((3, 3), dtype=bool)
        )


def test_one_dimensional_or_too_small_grids_return_insufficient_without_fabrication():
    result = summarize_equal_grid_subregions(
        np.array([[0.5]]), np.array([[0.2]]), np.array([[True]])
    )

    assert result["status"] == "INSUFFICIENT_GRID_DIMENSIONS"
    assert result["subregion_count"] == 0
    assert result["subregions"] == []
    assert result["interpolation_performed"] is False
