from datetime import date

import pytest

from crop_climate_kc_forecast import (
    CropClimateKcForecastError,
    build_crop_climate_kc_forecast,
)


def valid_forecast():
    return {
        "source_id": "open_meteo_forecast",
        "freshness": "FRESH",
        "cache_status": "NETWORK",
        "operational_recommendation_allowed": False,
        "requested_latitude": 15.5,
        "requested_longitude": 48.2,
        "timezone": "Asia/Aden",
        "attribution": "Open-Meteo",
        "data_license": "CC BY 4.0",
        "units": {
            "relative_humidity_2m_min_from_hourly": "%",
            "wind_speed_10m_mean_from_hourly": "m/s",
        },
        "hourly_climate_aggregation": {
            "source_id": "open_meteo_forecast_hourly",
            "method": "LOCAL_DAY_MIN_RH_AND_ARITHMETIC_MEAN_10M_WIND",
            "timezone": "Asia/Aden",
        },
        "records": [
            {
                "date": "2026-12-17",
                "climate_input_status": "COMPLETE_LOCAL_DAY_HOURLY_AGGREGATE",
                "relative_humidity_2m_min_from_hourly": 30.0,
                "wind_speed_10m_mean_from_hourly": 4.0,
            },
            {
                "date": "2026-12-18",
                "climate_input_status": "INCOMPLETE_HOURLY_COVERAGE",
                "relative_humidity_2m_min_from_hourly": None,
                "wind_speed_10m_mean_from_hourly": None,
            },
        ],
    }


def build(forecast):
    return build_crop_climate_kc_forecast(
        "TOMATO",
        forecast,
        farm_latitude=15.5,
        farm_longitude=48.2,
        farm_timezone="Asia/Aden",
        assessment_date=date(2026, 12, 17),
    )


def test_tomato_climate_adjustment_preserves_management_variant_ranges():
    result = build(valid_forecast())

    assert result["status"] == "AVAILABLE"
    assert result["daily"][0]["status"] == "ADJUSTED"
    assert result["daily"][0]["equation"] == "FAO56_EQ_62"
    assert result["daily"][0]["kc_mid_adjusted_range"]["min"] < result["daily"][0]["kc_mid_adjusted_range"]["max"]
    assert result["daily"][0]["kc_end_adjusted_range"]["min"] < result["daily"][0]["kc_end_adjusted_range"]["max"]
    assert result["daily"][0]["crop_height_source"] == "VERSIONED_CROP_REFERENCE_NOT_LIVE_CANOPY_OBSERVATION"
    assert result["daily"][0]["operational_use_allowed"] is False
    assert result["daily"][1]["status"] == "CLIMATE_INPUTS_INCOMPLETE"
    assert result["daily"][1]["kc_mid_adjusted_range"] is None


def test_forecast_must_match_farm_coordinates_and_timezone():
    forecast = valid_forecast()
    forecast["requested_longitude"] = 48.3
    with pytest.raises(CropClimateKcForecastError, match="coordinates"):
        build(forecast)

    forecast = valid_forecast()
    forecast["timezone"] = "Asia/Riyadh"
    with pytest.raises(CropClimateKcForecastError, match="timezone"):
        build(forecast)


def test_stale_forecast_is_not_used_for_climate_adjustment():
    forecast = valid_forecast()
    forecast["freshness"] = "STALE"
    forecast["cache_status"] = "STALE_CACHE"

    result = build(forecast)
    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "FORECAST_NOT_FRESH"


def test_forecast_with_invalid_aggregation_provenance_is_rejected():
    forecast = valid_forecast()
    forecast["hourly_climate_aggregation"]["method"] = "DAILY_MEAN_GUESS"
    with pytest.raises(CropClimateKcForecastError, match="provenance"):
        build(forecast)


def test_forecast_outside_assessment_horizon_is_rejected():
    forecast = valid_forecast()
    forecast["records"][0]["date"] = "2026-12-26"
    with pytest.raises(CropClimateKcForecastError, match="horizon"):
        build(forecast)


def test_missing_forecast_is_explicitly_unavailable():
    result = build_crop_climate_kc_forecast(
        "TOMATO",
        None,
        farm_latitude=15.5,
        farm_longitude=48.2,
        farm_timezone="Asia/Aden",
        assessment_date=date(2026, 12, 17),
    )
    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "FORECAST_NOT_SUPPLIED"
