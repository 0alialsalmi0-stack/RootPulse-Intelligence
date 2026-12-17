import pytest

from crop_soil_capacity import (
    CropSoilCapacityError,
    build_stage_specific_soil_capacity_reference,
)

DEPTHS = (
    "0-5cm", "5-15cm", "15-30cm",
    "30-60cm", "60-100cm", "100-200cm",
)


def assessed_soilgrids(*, missing_depths=()):
    profiles = {}
    for depth in DEPTHS:
        available = depth not in missing_depths
        profiles[depth] = {
            "available": available,
            "field_capacity_reference_33kPa_m3_m3": {
                "Q0.05": 0.28, "Q0.5": 0.32, "Q0.95": 0.42,
            } if available else {},
            "wilting_point_reference_1500kPa_m3_m3": {
                "Q0.05": 0.10, "Q0.5": 0.15, "Q0.95": 0.20,
            } if available else {},
        }
    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "evidence_class": "MODEL_ESTIMATE",
        "status": "AVAILABLE" if not missing_depths else "PARTIAL",
        "available": True,
        "depth_profiles": profiles,
    }


def root_range(minimum=0.3, maximum=0.3):
    return {
        "min": minimum,
        "max": maximum,
        "source_ids": ["AQUACROP_STAGE_ROOT_DEPTH_REFERENCE"],
    }


def test_stage_taw_integrates_root_depth_and_soil_quantiles():
    result = build_stage_specific_soil_capacity_reference(
        "TOMATO", root_range(), assessed_soilgrids()
    )

    assert result["status"] == "STAGE_TAW_RANGE_AVAILABLE"
    assert result["taw_range_mm"] == {
        "min": pytest.approx(24.0),
        "max": pytest.approx(96.0),
        "source_ids": [
            "AQUACROP_STAGE_ROOT_DEPTH_REFERENCE",
            "isric_soilgrids_v2_wcs_water_retention",
        ],
    }
    assert result["growth_stage_applied"] is True
    assert result["current_root_zone_depletion_calculated"] is False
    assert result["operational_use_allowed"] is False


def test_taw_upper_bound_expands_with_crop_stage_root_depth():
    from crop_stage_root_depth import resolve_crop_stage_root_depth

    soil = assessed_soilgrids()
    early_root = resolve_crop_stage_root_depth(
        crop_code="TOMATO",
        days_after_planting=1,
        soil_profile_depth_m=2.0,
        soil_profile_source_ids=["soilgrids-profile-0-200cm"],
    )["root_depth_range_m"]
    later_root = resolve_crop_stage_root_depth(
        crop_code="TOMATO",
        days_after_planting=30,
        soil_profile_depth_m=2.0,
        soil_profile_source_ids=["soilgrids-profile-0-200cm"],
    )["root_depth_range_m"]

    early = build_stage_specific_soil_capacity_reference("TOMATO", early_root, soil)
    later = build_stage_specific_soil_capacity_reference("TOMATO", later_root, soil)

    assert early["taw_range_mm"]["min"] == later["taw_range_mm"]["min"]
    assert later["taw_range_mm"]["max"] > early["taw_range_mm"]["max"]


def test_missing_required_soil_layer_defers_complete_taw_range():
    result = build_stage_specific_soil_capacity_reference(
        "TOMATO",
        root_range(0.3, 0.7),
        assessed_soilgrids(missing_depths={"30-60cm"}),
    )

    assert result["status"] == "STAGE_TAW_RANGE_UNAVAILABLE"
    assert result["taw_range_mm"] is None
    assert result["upper_taw_bound"]["missing_layers"] == ["30-60cm"]


def test_root_depth_beyond_soil_profile_is_deferred_without_extrapolation():
    result = build_stage_specific_soil_capacity_reference(
        "MAIZE_GRAIN", root_range(0.3, 2.3), assessed_soilgrids()
    )

    assert result["status"] == "DEFERRED_SOIL_PROFILE_TOO_SHALLOW"
    assert result["taw_range_mm"] is None
    assert result["reason"] == (
        "STAGE_ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE_NO_EXTRAPOLATION"
    )


def test_missing_stage_root_depth_returns_no_taw():
    result = build_stage_specific_soil_capacity_reference(
        "TOMATO", None, assessed_soilgrids()
    )

    assert result["status"] == "STAGE_ROOT_DEPTH_UNAVAILABLE"
    assert result["taw_range_mm"] is None


def test_stage_root_depth_requires_provenance_and_valid_order():
    with pytest.raises(CropSoilCapacityError, match="provenance"):
        build_stage_specific_soil_capacity_reference(
            "TOMATO", {"min": 0.3, "max": 0.7, "source_ids": []},
            assessed_soilgrids(),
        )
    with pytest.raises(CropSoilCapacityError, match="reversed"):
        build_stage_specific_soil_capacity_reference(
            "TOMATO", root_range(0.8, 0.3), assessed_soilgrids()
        )


def test_only_assessed_soilgrids_model_estimate_is_accepted():
    soil = assessed_soilgrids()
    soil["source_id"] = "unrecognized-source"
    with pytest.raises(CropSoilCapacityError, match="Only assessed SoilGrids"):
        build_stage_specific_soil_capacity_reference("TOMATO", root_range(), soil)
