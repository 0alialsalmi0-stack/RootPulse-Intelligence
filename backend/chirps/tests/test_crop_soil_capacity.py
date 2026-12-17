import pytest

from crop_soil_capacity import (
    CropSoilCapacityError,
    build_crop_soil_capacity_reference,
)


DEPTHS = (
    "0-5cm", "5-15cm", "15-30cm",
    "30-60cm", "60-100cm", "100-200cm",
)


def assessed_soilgrids(
    *,
    fc_q05=0.28,
    fc_q50=0.32,
    fc_q95=0.42,
    wp_q05=0.10,
    wp_q50=0.15,
    wp_q95=0.20,
    missing_depths=(),
    quality_conflict_depths=(),
):
    profiles = {}
    for depth in DEPTHS:
        conflicted = depth in quality_conflict_depths
        available = depth not in missing_depths and not conflicted
        profiles[depth] = {
            "available": available,
            "wv0033_status": "QUALITY_CONFLICTED" if conflicted else ("AVAILABLE" if available else "UNAVAILABLE"),
            "wv1500_status": "AVAILABLE" if available else ("QUALITY_CONFLICTED" if conflicted else "UNAVAILABLE"),
            "field_capacity_reference_33kPa_m3_m3": {
                "Q0.05": fc_q05,
                "Q0.5": fc_q50,
                "Q0.95": fc_q95,
            } if available else {},
            "wilting_point_reference_1500kPa_m3_m3": {
                "Q0.05": wp_q05,
                "Q0.5": wp_q50,
                "Q0.95": wp_q95,
            } if available else {},
        }
    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "evidence_class": "MODEL_ESTIMATE",
        "status": "AVAILABLE" if not missing_depths else "PARTIAL",
        "available": True,
        "depth_profiles": profiles,
    }


def test_maize_potential_root_zone_capacity_integrates_soil_layers_and_root_range():
    result = build_crop_soil_capacity_reference(
        "MAIZE_GRAIN",
        assessed_soilgrids(),
    )

    assert result["status"] == "REFERENCE_ENVELOPE_AVAILABLE"
    assert result["root_depth_reference_m"] == {
        "min": 0.6,
        "max": 1.5,
        "interpretation": "FAO_REFERENCE_EFFECTIVE_ROOT_DEPTH_RANGE_NOT_CURRENT_STAGE_ROOT_DEPTH",
    }
    assert result["outer_sensitivity_envelope"]["lower_taw_mm"] == pytest.approx(48.0)
    assert result["outer_sensitivity_envelope"]["upper_taw_mm"] == pytest.approx(480.0)
    assert result["outer_sensitivity_envelope"]["semantics"].startswith(
        "DETERMINISTIC_OUTER_SENSITIVITY_ENVELOPE"
    )
    assert result["growth_stage_applied"] is False
    assert result["current_effective_root_depth_inferred"] is False
    assert result["current_root_zone_depletion_calculated"] is False
    assert result["operational_use_allowed"] is False


def test_missing_deep_layer_produces_partial_envelope_without_extrapolation():
    result = build_crop_soil_capacity_reference(
        "MAIZE_GRAIN",
        assessed_soilgrids(missing_depths={"60-100cm"}),
    )

    assert result["status"] == "PARTIAL_REFERENCE_ENVELOPE"
    assert result["outer_sensitivity_envelope"]["lower_taw_mm"] == pytest.approx(48.0)
    assert result["outer_sensitivity_envelope"]["upper_taw_mm"] is None
    assert result["outer_sensitivity_envelope"]["upper_bound"]["missing_layers"] == [
        "60-100cm"
    ]


def test_crop_root_depth_beyond_two_meter_profile_is_not_extrapolated():
    result = build_crop_soil_capacity_reference(
        "DATE_PALM",
        assessed_soilgrids(),
    )

    assert result["status"] == "PARTIAL_REFERENCE_ENVELOPE"
    assert result["root_depth_max_exceeds_soil_profile"] is True
    assert result["outer_sensitivity_envelope"]["lower_taw_mm"] == pytest.approx(120.0)
    assert result["outer_sensitivity_envelope"]["upper_taw_mm"] is None
    assert result["outer_sensitivity_envelope"]["upper_bound"]["reason"] == (
        "CROP_ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE"
    )


def test_lower_outer_bound_clips_negative_marginal_difference_at_zero():
    result = build_crop_soil_capacity_reference(
        "POTATO",
        assessed_soilgrids(fc_q05=0.10, wp_q95=0.20),
    )

    lower = result["outer_sensitivity_envelope"]["lower_bound"]
    assert result["status"] == "REFERENCE_ENVELOPE_AVAILABLE"
    assert result["outer_sensitivity_envelope"]["lower_taw_mm"] == 0.0
    assert lower["clipped_layers"] == ["0-5cm", "5-15cm", "15-30cm", "30-60cm"]


def test_crop_without_root_depth_reference_is_not_given_a_soil_capacity_number():
    result = build_crop_soil_capacity_reference(
        "MANGO",
        assessed_soilgrids(),
    )

    assert result["status"] == "ROOT_DEPTH_REFERENCE_UNAVAILABLE"
    assert result["reason"] == "NO_SUPPORTED_ROOT_DEPTH_RANGE_FOR_CROP"
    assert "outer_sensitivity_envelope" not in result


def test_unknown_crop_is_not_given_an_invented_root_depth():
    result = build_crop_soil_capacity_reference(
        "UNKNOWN_CROP",
        assessed_soilgrids(),
    )

    assert result["status"] == "UNSUPPORTED_CROP"
    assert result["reason"] == "CROP_NOT_IN_VERSIONED_REFERENCE_CATALOGUE"


def test_rejects_soilgrids_evidence_with_wrong_identity_or_class():
    wrong_source = assessed_soilgrids()
    wrong_source["source_id"] = "other_soil_source"
    with pytest.raises(CropSoilCapacityError, match="Only assessed SoilGrids"):
        build_crop_soil_capacity_reference("MAIZE_GRAIN", wrong_source)

    wrong_class = assessed_soilgrids()
    wrong_class["evidence_class"] = "MEASURED"
    with pytest.raises(CropSoilCapacityError, match="Only assessed SoilGrids"):
        build_crop_soil_capacity_reference("MAIZE_GRAIN", wrong_class)


def test_rejects_non_finite_or_reversed_crop_root_depth_reference(monkeypatch):
    import crop_soil_capacity as capacity

    monkeypatch.setattr(
        capacity,
        "_crop_reference",
        lambda crop_code: {
            "code": crop_code,
            "root_depth_m": {"min": 1.2, "max": 0.8},
            "sources": ["FAO56_REV1_2025"],
        },
    )
    with pytest.raises(CropSoilCapacityError, match="reversed"):
        build_crop_soil_capacity_reference("MAIZE_GRAIN", assessed_soilgrids())

def test_lower_bound_also_refuses_root_depth_beyond_available_soil_profile(monkeypatch):
    import crop_soil_capacity as capacity

    monkeypatch.setattr(
        capacity,
        "_crop_reference",
        lambda crop_code: {
            "code": crop_code,
            "root_depth_m": {"min": 2.5, "max": 3.0},
            "sources": ["FAO56_REV1_2025"],
        },
    )
    result = build_crop_soil_capacity_reference(
        "DEEP_ROOTED_TEST_CROP",
        assessed_soilgrids(),
    )

    assert result["status"] == "REFERENCE_ENVELOPE_UNAVAILABLE"
    assert result["outer_sensitivity_envelope"]["lower_taw_mm"] is None
    assert result["outer_sensitivity_envelope"]["lower_bound"]["reason"] == (
        "ROOT_DEPTH_EXCEEDS_SOILGRIDS_PROFILE"
    )



def test_quality_conflicted_required_layer_is_identified_not_collapsed_to_missing():
    result = build_crop_soil_capacity_reference(
        "MAIZE_GRAIN",
        assessed_soilgrids(quality_conflict_depths={"30-60cm"}),
    )

    envelope = result["outer_sensitivity_envelope"]
    assert result["quality_conflict_layers"] == ["30-60cm"]
    assert envelope["lower_taw_mm"] is None
    assert envelope["lower_bound"]["reason"] == (
        "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_DEPTH_LAYER"
    )
    assert envelope["lower_bound"]["quality_conflict_layers"] == ["30-60cm"]
    assert envelope["upper_bound"]["quality_conflict_layers"] == ["30-60cm"]
    assert result["operational_use_allowed"] is False
