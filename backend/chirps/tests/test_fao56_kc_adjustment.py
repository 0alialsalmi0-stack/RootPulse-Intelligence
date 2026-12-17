import math

import pytest

from fao56_kc_adjustment import (
    Fao56KcAdjustmentError,
    WIND_10M_TO_2M_FACTOR,
    adjust_fao56_kc_for_climate,
)


def test_fao56_equation_62_adjusts_mid_and_end_kc_but_not_initial():
    result = adjust_fao56_kc_for_climate(
        kc_mid=1.2,
        kc_end=0.8,
        crop_height_m=1.5,
        wind_speed_10m_mean_m_s=4.0,
        relative_humidity_2m_min_percent=30.0,
    )

    u2 = 4.0 * WIND_10M_TO_2M_FACTOR
    delta = (0.04 * (u2 - 2.0) - 0.004 * (30.0 - 45.0)) * (1.5 / 3.0) ** 0.3
    assert result["status"] == "ADJUSTED"
    assert result["equation"] == "FAO56_EQ_62"
    assert result["kc_mid_adjusted_range"]["min"] == pytest.approx(1.2 + delta)
    assert result["kc_end_adjusted_range"]["min"] == pytest.approx(0.8 + delta)
    assert result["kc_initial_adjusted"] is False
    assert result["operational_use_allowed"] is False


def test_fao56_adjustment_preserves_outer_ranges_without_averaging():
    result = adjust_fao56_kc_for_climate(
        kc_mid={"min": 1.0, "max": 1.2},
        kc_end={"min": 0.7, "max": 0.9},
        crop_height_m={"min": 0.6, "max": 1.5},
        wind_speed_10m_mean_m_s={"min": 2.0, "max": 4.0},
        relative_humidity_2m_min_percent={"min": 30.0, "max": 50.0},
    )

    assert result["kc_mid_adjusted_range"]["min"] < result["kc_mid_adjusted_range"]["max"]
    assert result["kc_end_adjusted_range"]["min"] < result["kc_end_adjusted_range"]["max"]
    assert result["input_ranges_are_statistical_confidence_intervals"] is False
    assert result["wind_speed_2m_derived_m_s"]["min"] == pytest.approx(
        2.0 * WIND_10M_TO_2M_FACTOR
    )


@pytest.mark.parametrize(
    "kwargs,match",
    [
        (
            {
                "kc_mid": 1.2,
                "kc_end": 0.8,
                "crop_height_m": 1.5,
                "wind_speed_10m_mean_m_s": 1.0,
                "relative_humidity_2m_min_percent": 40.0,
            },
            "Derived 2 m wind speed",
        ),
        (
            {
                "kc_mid": 1.2,
                "kc_end": 0.8,
                "crop_height_m": 1.5,
                "wind_speed_10m_mean_m_s": 4.0,
                "relative_humidity_2m_min_percent": 15.0,
            },
            "minimum relative humidity",
        ),
        (
            {
                "kc_mid": 1.2,
                "kc_end": 0.8,
                "crop_height_m": 12.0,
                "wind_speed_10m_mean_m_s": 4.0,
                "relative_humidity_2m_min_percent": 40.0,
            },
            "crop_height_m",
        ),
        (
            {
                "kc_mid": 3.0,
                "kc_end": 0.8,
                "crop_height_m": 1.5,
                "wind_speed_10m_mean_m_s": 4.0,
                "relative_humidity_2m_min_percent": 30.0,
            },
            "Adjusted Kc_mid",
        ),
    ],
)
def test_fao56_adjustment_rejects_out_of_domain_inputs(kwargs, match):
    with pytest.raises(Fao56KcAdjustmentError, match=match):
        adjust_fao56_kc_for_climate(**kwargs)


def test_fao56_adjustment_rejects_boolean_and_non_finite_inputs():
    with pytest.raises(Fao56KcAdjustmentError, match="not boolean"):
        adjust_fao56_kc_for_climate(
            kc_mid=True,
            kc_end=0.8,
            crop_height_m=1.5,
            wind_speed_10m_mean_m_s=4.0,
            relative_humidity_2m_min_percent=30.0,
        )
    with pytest.raises(Fao56KcAdjustmentError, match="finite"):
        adjust_fao56_kc_for_climate(
            kc_mid=1.2,
            kc_end=0.8,
            crop_height_m=1.5,
            wind_speed_10m_mean_m_s=math.inf,
            relative_humidity_2m_min_percent=30.0,
        )
