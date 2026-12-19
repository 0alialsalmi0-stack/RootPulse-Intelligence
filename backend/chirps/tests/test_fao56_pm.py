import pytest

from fao56_pm import Fao56Et0Error, calculate_fao56_et0_daily


def standard_inputs():
    return {
        "tmax_c": 30.0,
        "tmin_c": 20.0,
        "rhmax_percent": 90.0,
        "rhmin_percent": 40.0,
        "wind_speed_2m_m_s": 2.0,
        "solar_radiation_mj_m2_day": 20.0,
        "elevation_m": 50.0,
        "latitude_deg": 15.3,
        "day_of_year": 180,
    }


def test_fao56_penman_monteith_reference_et0_is_reproducible():
    result = calculate_fao56_et0_daily(**standard_inputs())
    assert result["method"] == "FAO56_REV1_2025_PENMAN_MONTEITH_DAILY"
    assert result["et0_mm_day"] == pytest.approx(4.9472, abs=0.002)
    assert result["components"]["net_radiation_mj_m2_day"] > 0
    assert result["operational_use_allowed"] is False


@pytest.mark.parametrize("changes", [
    {"tmax_c": 10.0, "tmin_c": 20.0},
    {"rhmax_percent": 30.0, "rhmin_percent": 60.0},
    {"wind_speed_2m_m_s": float("nan")},
    {"solar_radiation_mj_m2_day": 46.0},
    {"day_of_year": 0},
])
def test_invalid_or_inconsistent_weather_inputs_are_rejected(changes):
    values = standard_inputs()
    values.update(changes)
    with pytest.raises(Fao56Et0Error):
        calculate_fao56_et0_daily(**values)


def test_wind_input_must_be_within_supported_physical_range():
    values = standard_inputs()
    values["wind_speed_2m_m_s"] = 100.0
    with pytest.raises(Fao56Et0Error):
        calculate_fao56_et0_daily(**values)


def test_relative_shortwave_radiation_is_limited_to_one_as_fao56_requires():
    values = standard_inputs()
    values["solar_radiation_mj_m2_day"] = 35.0
    result = calculate_fao56_et0_daily(**values)
    assert result["components"]["relative_shortwave_radiation_ratio"] == 1.0
    assert result["components"]["radiation_ratio_clamped_to_one"] is True


def test_low_shortwave_radiation_uses_fao56_minimum_ratio_for_net_longwave():
    values = standard_inputs()
    values["solar_radiation_mj_m2_day"] = 0.1
    result = calculate_fao56_et0_daily(**values)
    components = result["components"]
    assert components["relative_shortwave_radiation_ratio_raw"] < 0.3
    assert components["relative_shortwave_radiation_ratio"] == pytest.approx(0.3)
    assert components["radiation_ratio_clamped_to_minimum"] is True
    assert components["net_longwave_radiation_mj_m2_day"] > 0



def test_fao56_matches_independent_reference_implementation():
    """Compare with the independent pyet 1.5.0 implementation."""
    result = calculate_fao56_et0_daily(
        tmax_c=21.5,
        tmin_c=12.3,
        rhmax_percent=84.0,
        rhmin_percent=63.0,
        wind_speed_2m_m_s=2.78,
        solar_radiation_mj_m2_day=22.07,
        elevation_m=100.0,
        latitude_deg=50.8,
        day_of_year=187,
    )
    assert result["et0_mm_day"] == pytest.approx(3.9746, abs=0.002)



def test_fao56_example_18_is_a_shared_python_android_reference_fixture():
    # Uccle, Belgium, 6 July — FAO-56 Example 18.
    result = calculate_fao56_et0_daily(
        tmax_c=21.5,
        tmin_c=12.3,
        rhmax_percent=84.0,
        rhmin_percent=63.0,
        wind_speed_2m_m_s=2.078,
        solar_radiation_mj_m2_day=22.07,
        elevation_m=100.0,
        latitude_deg=50.80,
        day_of_year=187,
    )
    assert result["et0_mm_day"] == pytest.approx(3.88, abs=0.02)
    assert result["components"]["actual_vapour_pressure_kpa"] == pytest.approx(1.409, abs=0.02)
    assert result["operational_use_allowed"] is False
