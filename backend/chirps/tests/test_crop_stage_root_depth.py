import pytest

from crop_stage_root_depth import (
    CropRootDepthError,
    resolve_crop_stage_root_depth,
)


def resolve(crop="TOMATO", day=1, profile=2.0):
    return resolve_crop_stage_root_depth(
        crop_code=crop,
        days_after_planting=day,
        soil_profile_depth_m=profile,
        soil_profile_source_ids=["soilgrids-profile-0-200cm"],
    )


def test_tomato_starts_at_minimum_effective_root_depth():
    result = resolve(day=1)

    assert result["status"] == "AVAILABLE_REFERENCE_PRIOR"
    assert result["root_depth_range_m"]["min"] == 0.3
    assert result["root_depth_range_m"]["max"] == 0.3
    assert result["root_depth_model"] == "AQUACROP_CALENDAR_DAY_WELL_WATERED_POTENTIAL_CURVE"
    assert result["operational_use_allowed"] is False


def test_tomato_root_depth_upper_bound_grows_monotonically_until_maximum_day():
    early = resolve(day=10)
    middle = resolve(day=30)
    mature = resolve(day=55)

    assert early["root_depth_range_m"]["max"] < middle["root_depth_range_m"]["max"]
    assert middle["root_depth_range_m"]["max"] < mature["root_depth_range_m"]["max"]
    assert mature["root_depth_range_m"]["max"] == 1.0
    assert mature["root_depth_range_m"]["min"] == 0.3


def test_calendar_day_reference_reaches_crop_specific_maximum_root_depth():
    result = resolve(crop="WHEAT_SPRING", day=93)

    assert result["root_depth_range_m"]["min"] == 0.3
    assert result["root_depth_range_m"]["max"] == 1.5
    assert result["maximum_rooting_day"] == 93


def test_maize_is_deferred_when_reference_roots_exceed_soil_profile():
    result = resolve(crop="MAIZE_GRAIN", day=108, profile=2.0)

    assert result["status"] == "DEFERRED_SOIL_PROFILE_TOO_SHALLOW"
    assert result["maximum_reference_root_depth_m"] == 2.3
    assert result["root_depth_range_m"] is None
    assert result["operational_use_allowed"] is False


def test_unmapped_and_perennial_crops_are_not_assigned_generic_root_curves():
    for crop in ("SESAME", "DATE_PALM", "ALFALFA_HAY_AVERAGE", "SIDR"):
        result = resolve(crop=crop, day=30)
        assert result["status"] == "UNSUPPORTED_CROP_ROOT_DEPTH_REFERENCE"
        assert result["root_depth_range_m"] is None


@pytest.mark.parametrize("day", [0, -1, True, 1.5])
def test_days_after_planting_must_be_positive_integer(day):
    with pytest.raises(CropRootDepthError, match="positive integer"):
        resolve(day=day)


def test_soil_profile_requires_valid_depth_and_provenance():
    with pytest.raises(CropRootDepthError, match="soil_profile_depth_m"):
        resolve_crop_stage_root_depth(
            crop_code="TOMATO",
            days_after_planting=1,
            soil_profile_depth_m=0,
            soil_profile_source_ids=["soilgrids"],
        )
    with pytest.raises(CropRootDepthError, match="provenance"):
        resolve_crop_stage_root_depth(
            crop_code="TOMATO",
            days_after_planting=1,
            soil_profile_depth_m=2.0,
            soil_profile_source_ids=[],
        )


def test_root_depth_source_ids_are_pinned_and_repeatable():
    first = resolve(day=20)
    second = resolve(day=20)

    assert first["source_ids"] == second["source_ids"]
    assert any("0a80c7be932c855705dbbcdf0c7b8a5d673cc6fe" in item
               for item in first["source_ids"])
