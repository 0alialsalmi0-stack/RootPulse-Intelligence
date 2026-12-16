import pytest

from bounded_water_balance import (
    BoundedWaterBalanceError,
    analyze_bounded_root_zone_balance,
)


def parameter_ranges(**overrides):
    defaults = {
        "et0_mm_day": 5.0,
        "kc": 1.0,
        "p_at_et0_5": 0.5,
        "field_capacity": 0.30,
        "wilting_point": 0.15,
        "effective_root_depth_m": 0.8,
        "effective_soil_depth_m": 1.0,
        "previous_depletion_mm": 65.0,
        "effective_rainfall_mm": 0.0,
        "net_irrigation_applied_mm": 0.0,
    }
    defaults.update(overrides)
    return {
        name: {
            "min": value[0] if isinstance(value, tuple) else value,
            "max": value[1] if isinstance(value, tuple) else value,
            "source_ids": [f"test-source-{name}"],
        }
        for name, value in defaults.items()
    }


def test_all_valid_scenarios_trigger_without_claiming_probability_or_operational_advice():
    result = analyze_bounded_root_zone_balance(parameter_ranges())

    assert result["status"] == "IRRIGATION_TRIGGERED_ACROSS_GRID"
    assert result["scenario_count"] == 1
    assert result["valid_scenario_count"] == 1
    assert result["triggered_scenario_count"] == 1
    assert result["ranges_mm"]["total_available_water"] == {
        "minimum": 120.0, "maximum": 120.0
    }
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_depth_mm"] is None
    assert "NOT_PROBABILITY" in result["scenario_semantics"]


def test_all_valid_scenarios_can_agree_that_trigger_is_not_reached():
    ranges = parameter_ranges(previous_depletion_mm=20.0)
    result = analyze_bounded_root_zone_balance(ranges)

    assert result["status"] == "NO_IRRIGATION_TRIGGER_ACROSS_GRID"
    assert result["triggered_scenario_count"] == 0


def test_parameter_uncertainty_can_produce_disagreement_instead_of_a_false_point_answer():
    ranges = parameter_ranges(previous_depletion_mm=(50.0, 70.0))
    result = analyze_bounded_root_zone_balance(ranges)

    assert result["status"] == "UNCERTAIN_OR_INCOMPLETE_RANGE"
    assert 0 < result["triggered_scenario_count"] < result["valid_scenario_count"]
    assert result["ranges_mm"]["end_of_day_depletion"]["minimum"] < (
        result["ranges_mm"]["end_of_day_depletion"]["maximum"]
    )


def test_physically_invalid_combinations_are_counted_and_prevent_robust_status():
    ranges = parameter_ranges(
        field_capacity=(0.10, 0.20),
        wilting_point=0.15,
        previous_depletion_mm=1.0,
    )
    result = analyze_bounded_root_zone_balance(ranges)

    assert result["excluded_scenario_count"] > 0
    assert result["status"] == "UNCERTAIN_OR_INCOMPLETE_RANGE"
    assert result["operational_recommendation_allowed"] is False


def test_missing_source_provenance_is_rejected():
    ranges = parameter_ranges()
    ranges["et0_mm_day"]["source_ids"] = []

    with pytest.raises(BoundedWaterBalanceError, match="source_ids"):
        analyze_bounded_root_zone_balance(ranges)


@pytest.mark.parametrize("name,value", [
    ("et0_mm_day", {"min": -1, "max": 2, "source_ids": ["x"]}),
    ("kc", {"min": 0, "max": float("nan"), "source_ids": ["x"]}),
    ("previous_depletion_mm", {"min": 90, "max": 10, "source_ids": ["x"]}),
])
def test_invalid_or_non_finite_ranges_are_rejected(name, value):
    ranges = parameter_ranges()
    ranges[name] = value

    with pytest.raises(BoundedWaterBalanceError):
        analyze_bounded_root_zone_balance(ranges)


def test_full_ten_parameter_low_mid_high_grid_fits_supported_limit():
    ranges = parameter_ranges(
        et0_mm_day=(3.0, 7.0),
        kc=(0.7, 1.2),
        p_at_et0_5=(0.3, 0.7),
        field_capacity=(0.25, 0.35),
        wilting_point=(0.10, 0.20),
        effective_root_depth_m=(0.5, 1.0),
        effective_soil_depth_m=(1.0, 1.5),
        previous_depletion_mm=(10.0, 50.0),
        effective_rainfall_mm=(0.0, 5.0),
        net_irrigation_applied_mm=(0.0, 5.0),
    )

    result = analyze_bounded_root_zone_balance(ranges)

    assert result["scenario_count"] == 59049
    assert result["valid_scenario_count"] > 0
    assert result["operational_recommendation_allowed"] is False


def test_scenario_explosion_is_bounded():
    ranges = parameter_ranges(
        et0_mm_day=(1.0, 8.0),
        kc=(0.5, 1.5),
        p_at_et0_5=(0.3, 0.7),
        field_capacity=(0.25, 0.35),
        wilting_point=(0.10, 0.20),
        effective_root_depth_m=(0.5, 1.0),
        previous_depletion_mm=(10.0, 50.0),
        effective_rainfall_mm=(0.0, 10.0),
        net_irrigation_applied_mm=(0.0, 5.0),
    )

    with pytest.raises(BoundedWaterBalanceError, match="Scenario grid"):
        analyze_bounded_root_zone_balance(ranges, max_scenarios=100)
