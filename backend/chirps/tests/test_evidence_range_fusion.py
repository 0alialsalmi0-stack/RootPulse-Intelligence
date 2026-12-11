import pytest

from evidence_range_fusion import EvidenceFusionError, fuse_parameter_ranges


EXPECTED = {
    "farm_id": "farm-1",
    "crop_code": "TOMATO",
    "growth_stage_code": "MID_SEASON",
    "soil_layer_top_cm": 0.0,
    "soil_layer_bottom_cm": 30.0,
    "valid_date": "2026-12-10",
}


def candidate(source_id, lower, upper, evidence_class="REFERENCE_PRIOR", **extra):
    return {
        "parameter": "field_capacity",
        "unit": "m3/m3",
        "lower": lower,
        "upper": upper,
        "evidence_class": evidence_class,
        "source_id": source_id,
        "context": {
            "farm_id": "farm-1",
            "soil_layer_top_cm": 0.0,
            "soil_layer_bottom_cm": 30.0,
        },
        **extra,
    }


def test_same_tier_overlapping_evidence_uses_conservative_envelope_not_average():
    result = fuse_parameter_ranges([
        candidate("soil_map_a", 0.20, 0.30),
        candidate("soil_map_b", 0.25, 0.35),
    ], expected_context=EXPECTED)

    resolved = result["parameter_ranges"]["field_capacity"]
    assert result["status"] == "RESOLVED"
    assert resolved["min"] == pytest.approx(0.20)
    assert resolved["max"] == pytest.approx(0.35)
    assert resolved["source_ids"] == ["soil_map_a", "soil_map_b"]
    assert "NO_AVERAGING" in resolved["fusion_method"]


def test_disjoint_same_tier_sources_are_flagged_as_conflict():
    result = fuse_parameter_ranges([
        candidate("lab_a", 0.20, 0.24, "MEASURED"),
        candidate("lab_b", 0.31, 0.36, "MEASURED"),
    ], expected_context=EXPECTED)

    assert result["status"] == "CONFLICTED"
    assert result["conflicted_parameters"] == ["field_capacity"]
    assert result["parameter_ranges"]["field_capacity"]["status"] == "CONFLICTED"
    assert result["operational_recommendation_allowed"] is False


def test_lower_tier_sources_cannot_narrow_measured_range():
    result = fuse_parameter_ranges([
        candidate("lab", 0.22, 0.32, "MEASURED"),
        candidate("reference", 0.25, 0.27, "REFERENCE_PRIOR"),
    ], expected_context=EXPECTED)

    resolved = result["parameter_ranges"]["field_capacity"]
    assert resolved["min"] == pytest.approx(0.22)
    assert resolved["max"] == pytest.approx(0.32)
    assert resolved["source_ids"] == ["lab"]
    assert resolved["lower_rank_candidate_count"] == 1


def test_context_mismatch_is_audited_and_excluded():
    wrong = candidate("wrong_depth", 0.2, 0.3)
    wrong["context"]["soil_layer_bottom_cm"] = 60.0
    result = fuse_parameter_ranges([wrong], expected_context=EXPECTED)

    assert result["status"] == "RESOLVED_WITH_GAPS"
    assert "field_capacity" not in result["parameter_ranges"]
    assert result["excluded_candidates"][0]["source_id"] == "wrong_depth"
    assert result["excluded_candidates"][0]["mismatched_context_keys"] == [
        "soil_layer_bottom_cm"
    ]


def test_missing_parameter_context_is_excluded_not_trusted():
    incomplete = candidate("missing_depth", 0.2, 0.3)
    incomplete["context"].pop("soil_layer_bottom_cm")
    result = fuse_parameter_ranges([incomplete], expected_context=EXPECTED)

    assert result["status"] == "RESOLVED_WITH_GAPS"
    assert result["excluded_candidates"][0]["reason"] == "CONTEXT_FIELDS_MISSING"


def test_unit_mismatch_requires_explicit_conversion():
    with pytest.raises(EvidenceFusionError, match="unit must be"):
        fuse_parameter_ranges([
            candidate("source", 20, 30, unit="%"),
        ], expected_context=EXPECTED)


def test_unknown_evidence_tier_is_rejected():
    with pytest.raises(EvidenceFusionError, match="evidence_class"):
        fuse_parameter_ranges([
            candidate("source", 0.2, 0.3, "GUESSED"),
        ], expected_context=EXPECTED)


def test_boolean_and_non_finite_bounds_are_rejected():
    with pytest.raises(EvidenceFusionError, match="numeric"):
        fuse_parameter_ranges([
            candidate("source", True, 0.3),
        ], expected_context=EXPECTED)
    with pytest.raises(EvidenceFusionError, match="finite"):
        fuse_parameter_ranges([
            candidate("source", 0.2, float("inf")),
        ], expected_context=EXPECTED)


def test_different_physical_parameters_keep_distinct_units():
    et0 = {
        "parameter": "et0_mm_day",
        "unit": "mm/day",
        "lower": 3.0,
        "upper": 6.0,
        "evidence_class": "MODEL_ESTIMATE",
        "source_id": "weather_model",
        "context": {"farm_id": "farm-1", "valid_date": "2026-12-10"},
    }
    result = fuse_parameter_ranges([
        candidate("soil", 0.2, 0.3),
        et0,
    ], expected_context=EXPECTED)

    assert result["parameter_ranges"]["field_capacity"]["unit"] == "m3/m3"
    assert result["parameter_ranges"]["et0_mm_day"]["unit"] == "mm/day"


def test_expected_context_is_mandatory():
    with pytest.raises(TypeError):
        fuse_parameter_ranges([candidate("soil", 0.2, 0.3)])
