import pytest

from crop_reference_catalog import (
    CropReferenceError,
    list_crop_references,
    validate_crop_context,
)


def test_crop_catalog_is_versioned_and_reference_only():
    result = list_crop_references()
    assert result["catalog_id"] == "ROOTPULSE_FAO56_REV1_2025_REFERENCE"
    assert result["operational_use_allowed"] is False
    assert len(result["crops"]) >= 20


def test_tomato_management_scenario_requires_matching_context():
    result = validate_crop_context(
        "TOMATO",
        "MID_SEASON",
        "fresh_market",
        {"crop_height_m": 0.6},
    )
    assert result["management_scenario_id"] == "fresh_market"
    assert result["reference_only"] is True


def test_tree_crop_requires_explicit_scenario_and_canopy_context():
    with pytest.raises(CropReferenceError):
        validate_crop_context("MANGO", "MID_SEASON")
    result = validate_crop_context(
        "MANGO",
        "MID_SEASON",
        "young",
        {
            "plant_age_years": 2,
            "ground_cover_fraction": 0.2,
            "crop_height_m": 1.5,
        },
    )
    assert result["management_scenario_id"] == "young"


def test_rejects_management_context_outside_scenario_range():
    with pytest.raises(CropReferenceError):
        validate_crop_context(
            "MANGO",
            "MID_SEASON",
            "young",
            {
                "plant_age_years": 2,
                "ground_cover_fraction": 0.3,
                "crop_height_m": 1.5,
            },
        )


def test_rejects_unknown_crop_or_growth_stage():
    with pytest.raises(CropReferenceError):
        validate_crop_context("UNKNOWN", "MID_SEASON")
    with pytest.raises(CropReferenceError):
        validate_crop_context("TOMATO", "FRUITING")
