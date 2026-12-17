import math

import pytest

from fao56_kc_adjustment import (
    Fao56KcAdjustmentError,
    WIND_10M_TO_2M_FACTOR,
    adjust_fao56_stage_kc_for_climate,
)


def stage_inputs(**overrides):
    values = {
        "kc_mid_tab": 1.2,
        "kc_end_tab": 0.8,
        "mid_season_crop_height_m": 1.5,
        "mid_season_wind_speed_10m_mean_m_s": 4.0,
        "mid_season_relative_humidity_2m_min_percent": 30.0,
        "late_season_crop_height_m": 1.0,
        "late_season_wind_speed_10m_mean_m_s": 2.67,
        "late_season_relative_humidity_2m_min_percent": 50.0,
    }
    values.update(overrides)
    return values


def test_mid_and_end_kc_use_separate_fao56_stage_mean_climate_inputs():
    result = adjust_fao56_stage_kc_for_climate(**stage_inputs())

    u2_mid = 4.0 * WIND_10M_TO_2M_FACTOR
    delta_mid = (
        0.04 * (u2_mid - 2.0) - 0.004 * (30.0 - 45.0)
    ) * (1.5 / 3.0) ** 0.3
    u2_end = 2.67 * WIND_10M_TO_2M_FACTOR
    delta_end = (
        0.04 * (u2_end - 2.0) - 0.004 * (50.0 - 45.0)
    ) * (1.0 / 3.0) ** 0.3

    assert result["status"] == "ADJUSTED"
    assert result["reference_edition"] == "FAO56_REVISED_2025"
    assert result["equation_kc_mid"] == "FAO56_REV1_2025_EQ_6_16"
    assert result["equation_kc_end"] == "FAO56_REV1_2025_EQ_6_19"
    assert result["kc_mid_adjusted_range"]["min"] == pytest.approx(1.2 + delta_mid)
    assert result["kc_end_adjusted_range"]["min"] == pytest.approx(0.8 + delta_end)
    assert result["mid_season_stage_mean_inputs"]["climate_period_semantics"] == (
        "MEAN_OVER_MID_SEASON_GROWTH_STAGE"
    )
    assert result["late_season_stage_mean_inputs"]["climate_period_semantics"] == (
        "MEAN_OVER_LATE_SEASON_GROWTH_STAGE"
    )
    assert result["operational_use_allowed"] is False


def test_kc_end_at_or_below_045_is_not_climate_adjusted():
    result = adjust_fao56_stage_kc_for_climate(
        **stage_inputs(
            kc_end_tab={"min": 0.3, "max": 0.45},
            late_season_crop_height_m=None,
            late_season_wind_speed_10m_mean_m_s=None,
            late_season_relative_humidity_2m_min_percent=None,
        )
    )

    assert result["kc_end_adjustment_status"] == "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
    assert result["kc_end_adjusted_range"] == {
        "min": 0.3, "max": 0.45, "units": "dimensionless"
    }


def test_kc_end_range_crossing_045_preserves_adjusted_and_unadjusted_branches():
    result = adjust_fao56_stage_kc_for_climate(
        **stage_inputs(kc_end_tab={"min": 0.4, "max": 0.5})
    )

    assert result["kc_end_adjustment_status"] == (
        "PARTIALLY_ADJUSTED_KC_END_RANGE_CROSSES_0_45"
    )
    assert result["kc_end_adjusted_range"]["min"] <= 0.4
    assert result["kc_end_adjusted_range"]["max"] >= 0.45
    assert result["kc_end_adjusted_range"]["max"] != pytest.approx(0.5)


def test_kc_end_above_threshold_without_late_season_climate_stays_unadjusted():
    result = adjust_fao56_stage_kc_for_climate(
        **stage_inputs(
            late_season_crop_height_m=None,
            late_season_wind_speed_10m_mean_m_s=None,
            late_season_relative_humidity_2m_min_percent=None,
        )
    )

    assert result["kc_end_adjustment_status"] == "LATE_SEASON_STAGE_MEAN_CLIMATE_INPUTS_MISSING"
    assert result["kc_end_adjusted_range"] is None
    assert result["kc_end_tabulated_range"]["min"] == 0.8


@pytest.mark.parametrize(
    "kwargs,match",
    [
        (
            stage_inputs(mid_season_crop_height_m={"min": 0.1, "max": 1.5}),
            "strictly within",
        ),
        (
            stage_inputs(mid_season_wind_speed_10m_mean_m_s=1.0),
            "derived 2 m wind speed",
        ),
        (
            stage_inputs(mid_season_relative_humidity_2m_min_percent=15.0),
            "within \[20.0, 80.0\]",
        ),
        (
            stage_inputs(late_season_crop_height_m=16.0),
            "within \[0.1, 15.0\]",
        ),
        (
            stage_inputs(kc_mid_tab=True),
            "not boolean",
        ),
    ],
)
def test_stage_climate_adjustment_rejects_out_of_domain_inputs(kwargs, match):
    with pytest.raises(Fao56KcAdjustmentError, match=match):
        adjust_fao56_stage_kc_for_climate(**kwargs)


def test_stage_climate_adjustment_rejects_non_finite_inputs():
    with pytest.raises(Fao56KcAdjustmentError, match="finite"):
        adjust_fao56_stage_kc_for_climate(
            **stage_inputs(mid_season_wind_speed_10m_mean_m_s=math.inf)
        )


def test_adjustment_accepts_versioned_crop_catalogue_parameter_shapes():
    result = adjust_fao56_stage_kc_for_climate(
        **stage_inputs(
            kc_mid_tab={"value": 1.2},
            kc_end_tab={"range": [0.8, 0.9]},
        )
    )
    assert result["kc_mid_tabulated_range"]["min"] == 1.2
    assert result["kc_end_tabulated_range"]["max"] == 0.9
