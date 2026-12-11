import pytest

from weather_comparison import WeatherComparisonError, compare_weather_products


def product(source_id, model_id, et0, rain, evidence_class="MODEL_ESTIMATE"):
    return {
        "source_id": source_id,
        "model_id": model_id,
        "dataset": source_id,
        "evidence_class": evidence_class,
        "requested_latitude": 15.3,
        "requested_longitude": 49.1,
        "timezone": "Asia/Aden",
        "units": {
            "et0_fao_evapotranspiration": "mm/day",
            "precipitation_sum": "mm/day",
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
            "relative_humidity_2m_mean": "%",
            "relative_humidity_2m_max": "%",
            "relative_humidity_2m_min": "%",
            "wind_speed_10m_mean": "m/s",
            "wind_speed_10m_max": "m/s",
            "shortwave_radiation_sum": "MJ/m²/day",
        },
        "records": [
            {
                "date": "2026-11-30",
                "et0_fao_evapotranspiration": et0,
                "precipitation_sum": rain,
                "temperature_2m_max": 31.0,
                "temperature_2m_min": 20.0,
                "relative_humidity_2m_mean": 50.0,
                "relative_humidity_2m_max": 80.0,
                "relative_humidity_2m_min": 30.0,
                "wind_speed_10m_mean": 3.0,
                "wind_speed_10m_max": 6.0,
                "shortwave_radiation_sum": 22.0,
            },
            {
                "date": "2026-12-01",
                "et0_fao_evapotranspiration": None,
                "precipitation_sum": rain,
                "temperature_2m_max": 32.0,
                "temperature_2m_min": 21.0,
                "relative_humidity_2m_mean": 51.0,
                "relative_humidity_2m_max": 81.0,
                "relative_humidity_2m_min": 31.0,
                "wind_speed_10m_mean": 3.1,
                "wind_speed_10m_max": 6.1,
                "shortwave_radiation_sum": 23.0,
            },
        ],
    }


def test_comparison_reports_model_disagreement_without_calibration():
    forecast = product("forecast_archive", "ecmwf_ifs", 5.0, 1.0)
    reanalysis = product("era5_archive", "era5_seamless", 4.0, 2.0)

    result = compare_weather_products(forecast, reanalysis)

    assert result["comparison_type"] == "MODEL_TO_MODEL_DISAGREEMENT_NOT_VALIDATION"
    assert result["common_date_count"] == 2
    assert result["summary"]["et0_fao_evapotranspiration"]["n"] == 1
    assert result["summary"]["et0_fao_evapotranspiration"]["mean_signed_difference"] == 1.0
    assert result["summary"]["precipitation_sum"]["mean_signed_difference"] == -1.0
    assert result["automatic_bias_correction_applied"] is False
    assert result["operational_recommendation_allowed"] is False


def test_comparison_uses_only_common_dates():
    forecast = product("forecast_archive", "ecmwf_ifs", 5.0, 1.0)
    reanalysis = product("era5_archive", "era5_seamless", 4.0, 2.0)
    reanalysis["records"].pop()

    result = compare_weather_products(forecast, reanalysis)

    assert result["common_date_count"] == 1
    assert result["compared_dates"] == ["2026-11-30"]


def test_comparison_rejects_same_source_and_non_model_inputs():
    same = product("same", "x", 5.0, 1.0)
    with pytest.raises(WeatherComparisonError, match="distinct"):
        compare_weather_products(same, same)

    forecast = product("forecast", "x", 5.0, 1.0, evidence_class="MEASURED")
    reanalysis = product("reanalysis", "y", 4.0, 2.0)
    with pytest.raises(WeatherComparisonError, match="MODEL_ESTIMATE"):
        compare_weather_products(forecast, reanalysis)


def test_comparison_rejects_non_finite_values():
    forecast = product("forecast", "x", float("inf"), 1.0)
    reanalysis = product("reanalysis", "y", 4.0, 2.0)
    with pytest.raises(WeatherComparisonError, match="finite"):
        compare_weather_products(forecast, reanalysis)


def test_comparison_handles_no_overlapping_dates():
    forecast = product("forecast", "x", 5.0, 1.0)
    reanalysis = product("reanalysis", "y", 4.0, 2.0)
    reanalysis["records"][0]["date"] = "2026-12-10"
    reanalysis["records"][1]["date"] = "2026-12-11"

    result = compare_weather_products(forecast, reanalysis)

    assert result["common_date_count"] == 0
    assert result["daily_differences"] == []
    assert result["summary"]["et0_fao_evapotranspiration"]["n"] == 0
