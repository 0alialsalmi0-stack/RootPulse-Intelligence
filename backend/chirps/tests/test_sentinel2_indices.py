import numpy as np
import pytest

from sentinel2_indices import calculate_sentinel2_indices


def test_calculates_indices_from_aligned_surface_reflectance():
    red = np.full((5, 5), 0.2)
    nir = np.full((5, 5), 0.6)
    swir = np.full((5, 5), 0.3)
    scl = np.full((5, 5), 4)
    result = calculate_sentinel2_indices(red, nir, swir, scl)
    assert result["status"] == "USABLE_SURFACE_INDICATORS"
    assert result["valid_pixel_count"] == 25
    assert result["ndvi_median"] == pytest.approx(0.5, abs=1e-6)
    assert result["ndmi_median"] == pytest.approx(1 / 3, abs=1e-6)
    assert result["root_zone_soil_moisture_estimated"] is False
    assert result["operational_recommendation_allowed"] is False


def test_cloud_shadow_and_water_classes_are_excluded():
    red = np.full((5, 5), 0.2)
    nir = np.full((5, 5), 0.6)
    swir = np.full((5, 5), 0.3)
    scl = np.full((5, 5), 9)
    result = calculate_sentinel2_indices(red, nir, swir, scl)
    assert result["status"] == "INSUFFICIENT_VALID_PIXELS"
    assert result["valid_pixel_count"] == 0
    assert result["ndvi_median"] is None


def test_rejects_unaligned_bands():
    with pytest.raises(ValueError):
        calculate_sentinel2_indices(
            np.ones((5, 5)), np.ones((5, 5)),
            np.ones((4, 4)), np.full((5, 5), 4)
        )


def test_rejects_out_of_range_reflectance():
    red = np.full((5, 5), 0.2)
    nir = np.full((5, 5), 2.0)
    swir = np.full((5, 5), 0.3)
    scl = np.full((5, 5), 4)
    result = calculate_sentinel2_indices(red, nir, swir, scl)
    assert result["status"] == "INSUFFICIENT_VALID_PIXELS"



def test_valid_fraction_counts_only_pixels_used_in_both_indices():
    red = np.full((5, 5), 0.2)
    nir = np.full((5, 5), 0.6)
    swir = np.full((5, 5), 0.3)
    scl = np.full((5, 5), 4)
    # Five pixels pass SCL/reflectance screening but have zero NDVI denominator.
    red[0, :5] = 0.0
    nir[0, :5] = 0.0
    result = calculate_sentinel2_indices(red, nir, swir, scl, minimum_valid_pixels=1)
    assert result["valid_pixel_count"] == 20
    assert result["valid_pixel_fraction"] == pytest.approx(0.8)
