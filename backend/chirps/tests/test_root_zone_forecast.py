import pytest

from root_zone_forecast import RootZoneForecastError, forecast_root_zone_balance


def bounds(low, high=None, source="test_reference"):
    return {
        "min": low,
        "max": low if high is None else high,
        "source_ids": [source],
    }


def payload(
    *,
    depletion=(10.0, 10.0),
    fc=(0.30, 0.30),
    wp=(0.15, 0.15),
    root=(0.8, 0.8),
    soil=(1.0, 1.0),
    p=(0.5, 0.5),
    kc=(1.0, 1.0),
    et0=(4.0, 4.0),
    rain=(0.0, 0.0),
    irrigation=(0.0, 0.0),
    days=2,
):
    start = "2026-12-17"
    parameter_ranges = {
        "field_capacity": bounds(*fc, source="soilgrids_fc_q05_q95"),
        "wilting_point": bounds(*wp, source="soilgrids_wp_q05_q95"),
        "effective_root_depth_m": bounds(*root, source="fao_root_depth_reference"),
        "effective_soil_depth_m": bounds(*soil, source="soil_profile_depth"),
        "p_at_et0_5": bounds(*p, source="fao56_p_reference"),
        "kc": bounds(*kc, source="fao56_kc_reference"),
        "initial_depletion_mm": bounds(*depletion, source="bounded_model_spinup"),
    }
    daily_forcing = []
    from datetime import date, timedelta
    first = date.fromisoformat(start)
    for index in range(days):
        day = (first + timedelta(days=index)).isoformat()
        daily_forcing.append({
            "date": day,
            "et0_mm_day": bounds(*et0, source="open_meteo_forecast_et0"),
            "effective_rainfall_mm": bounds(*rain, source="effective_rainfall_model_range"),
            "net_irrigation_applied_mm": bounds(*irrigation, source="farmer_logged_irrigation"),
        })
    return {
        "farm_id": "farm-test-01",
        "crop_code": "TOMATO",
        "timezone": "Asia/Aden",
        "start_date": start,
        "parameter_ranges": parameter_ranges,
        "daily_forcing": daily_forcing,
    }


def test_no_trigger_when_depletion_remains_below_raw():
    result = forecast_root_zone_balance(payload())

    assert result["status"] == "NO_TRIGGER_THROUGHOUT_FORECAST"
    assert result["daily_forecast"][0]["status"] == "NO_IRRIGATION_TRIGGER_ACROSS_ENVELOPE"
    assert result["daily_forecast"][0]["root_zone_depletion_mm"] == {
        "min": 14.0, "max": 14.0
    }
    assert result["operational_irrigation_instruction_allowed"] is False
    assert result["irrigation_depth_mm"] is None


def test_trigger_is_detected_from_daily_balance_not_elapsed_days():
    result = forecast_root_zone_balance(payload(depletion=(62.0, 62.0), days=2))

    assert result["daily_forecast"][0]["status"] == "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE"
    assert result["daily_forecast"][1]["status"] == "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE"


def test_initial_state_uncertainty_is_preserved_instead_of_forced_to_field_capacity():
    result = forecast_root_zone_balance(payload(depletion=(20.0, 70.0)))

    assert result["daily_forecast"][0]["status"] == "TRIGGER_UNCERTAIN_ACROSS_ENVELOPE"
    assert result["daily_forecast"][0]["root_zone_depletion_mm"]["min"] < (
        result["daily_forecast"][0]["root_zone_depletion_mm"]["max"]
    )


def test_effective_rainfall_and_actual_irrigation_reduce_depletion():
    dry = forecast_root_zone_balance(payload(depletion=(55.0, 55.0), days=1))
    wet = forecast_root_zone_balance(payload(
        depletion=(55.0, 55.0), rain=(8.0, 10.0), irrigation=(4.0, 4.0), days=1
    ))

    assert wet["daily_forecast"][0]["root_zone_depletion_mm"]["max"] < (
        dry["daily_forecast"][0]["root_zone_depletion_mm"]["max"]
    )


def test_forecast_requires_consecutive_dates():
    item = payload(days=2)
    item["daily_forcing"][1]["date"] = "2026-12-19"

    with pytest.raises(RootZoneForecastError, match="consecutive"):
        forecast_root_zone_balance(item)


def test_raw_rainfall_is_not_accepted_as_effective_rainfall_without_provenance():
    item = payload(days=1)
    item["daily_forcing"][0]["effective_rainfall_mm"]["source_ids"] = []

    with pytest.raises(RootZoneForecastError, match="provenance"):
        forecast_root_zone_balance(item)


@pytest.mark.parametrize("field,value", [
    ("field_capacity", {"min": 0.1, "max": 0.1, "source_ids": ["soil"]}),
    ("kc", {"min": 0.1, "max": float("nan"), "source_ids": ["crop"]}),
    ("initial_depletion_mm", {"min": 10, "max": 5, "source_ids": ["spinup"]}),
])
def test_invalid_static_ranges_are_rejected(field, value):
    item = payload()
    item["parameter_ranges"][field] = value

    with pytest.raises(RootZoneForecastError):
        forecast_root_zone_balance(item)


def test_no_physically_valid_soil_scenarios_are_rejected():
    with pytest.raises(RootZoneForecastError, match="physically valid"):
        forecast_root_zone_balance(payload(fc=(0.10, 0.10), wp=(0.15, 0.15)))


def test_root_depth_cannot_exceed_soil_profile_depth():
    with pytest.raises(RootZoneForecastError, match="physically valid"):
        forecast_root_zone_balance(payload(root=(1.2, 1.2), soil=(1.0, 1.0)))


def test_forecast_horizon_is_limited_to_seven_days():
    with pytest.raises(RootZoneForecastError, match="1 to 7"):
        forecast_root_zone_balance(payload(days=8))


def test_every_parameter_range_requires_source_ids():
    item = payload()
    item["parameter_ranges"]["kc"]["source_ids"] = []

    with pytest.raises(RootZoneForecastError, match="provenance"):
        forecast_root_zone_balance(item)


def test_invalid_farm_timezone_is_rejected():
    item = payload()
    item["timezone"] = "Not/A_Real_Zone"

    with pytest.raises(RootZoneForecastError, match="IANA timezone"):
        forecast_root_zone_balance(item)



def test_summary_preserves_a_trigger_reached_later_in_the_forecast():
    result = forecast_root_zone_balance(payload(
        depletion=(50.0, 50.0),
        et0=(5.0, 5.0),
        days=3,
    ))

    assert result["daily_forecast"][0]["status"] == "NO_IRRIGATION_TRIGGER_ACROSS_ENVELOPE"
    assert result["daily_forecast"][1]["status"] == "IRRIGATION_TRIGGERED_ACROSS_ENVELOPE"
    assert result["status"] == "TRIGGER_REACHED_IN_PART_OF_FORECAST"
