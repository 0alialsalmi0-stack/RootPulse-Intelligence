import pytest

from fao56_reference import Fao56ReferenceError, calculate_fao56_et0_reference


def test_fao56_example_18_matches_published_reference_value():
    result = calculate_fao56_et0_reference(
        day_of_year=187,
        latitude_deg=50.80,
        elevation_m=100,
        tmin_c=12.3,
        tmax_c=21.5,
        rhmax_percent=84,
        rhmin_percent=63,
        wind_2m_m_s=2.078,
        solar_radiation_mj_m2_day=22.07,
    )
    assert result["et0_mm_day"] == pytest.approx(3.88, abs=0.02)
    assert result["implementation_class"] == "INDEPENDENT_PYTHON_REFERENCE_ORACLE"


def test_fao56_reference_rejects_invalid_humidity_and_solar_radiation():
    common = {
        "day_of_year": 187,
        "latitude_deg": 50.80,
        "elevation_m": 100,
        "tmin_c": 12.3,
        "tmax_c": 21.5,
        "rhmax_percent": 84,
        "rhmin_percent": 63,
        "wind_2m_m_s": 2.078,
        "solar_radiation_mj_m2_day": 22.07,
    }
    invalid_rh = {**common, "rhmax_percent": 40, "rhmin_percent": 63}
    with pytest.raises(Fao56ReferenceError, match="Relative humidity"):
        calculate_fao56_et0_reference(**invalid_rh)
    invalid_solar = {**common, "solar_radiation_mj_m2_day": 100}
    with pytest.raises(Fao56ReferenceError, match="implausibly greater"):
        calculate_fao56_et0_reference(**invalid_solar)
