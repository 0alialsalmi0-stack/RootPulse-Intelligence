from __future__ import annotations

import pytest

from weather_hazard_assessment import (
    WeatherHazardAssessmentError,
    assess_weather_hazards,
)


def weather(records, units=None):
    return {
        "source_id": "open_meteo_forecast",
        "evidence_class": "FORECAST",
        "timezone": "Asia/Aden",
        "units": units or {
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
            "precipitation_sum": "mm",
            "wind_speed_10m_max": "m/s",
            "relative_humidity_2m_mean": "%",
        },
        "records": records,
    }


def record(day, **values):
    return {
        "date": day,
        "temperature_2m_max": values.get("tmax"),
        "temperature_2m_min": values.get("tmin"),
        "precipitation_sum": values.get("rain"),
        "wind_speed_10m_max": values.get("wind"),
        "relative_humidity_2m_mean": values.get("rh"),
    }


def rule(**overrides):
    value = {
        "rule_id": "tomato-heat-watch",
        "hazard_type": "HEAT_STRESS_SCREEN",
        "variable": "temperature_2m_max",
        "operator": "gte",
        "threshold": 38,
        "unit": "°C",
        "severity": "WATCH",
        "minimum_consecutive_days": 2,
        "source": {
            "source_id": "approved_crop_reference",
            "citation": "Published crop-specific threshold, reviewed 2026-01",
        },
        "applicability": {
            "crop_codes": ["TOMATO"],
            "region_code": "YE-HU",
        },
    }
    value.update(overrides)
    return value


def test_source_backed_crop_region_rule_emits_consecutive_alert():
    result = assess_weather_hazards(
        weather([
            record("2026-06-01", tmax=39, tmin=24),
            record("2026-06-02", tmax=40, tmin=25),
            record("2026-06-03", tmax=36, tmin=23),
        ]),
        [rule()],
        crop_code="tomato",
        region_code="YE-HU",
    )
    assert result["status"] == "ALERTS_FOUND"
    assert result["alert_count"] == 1
    alert = result["alerts"][0]
    assert alert["start_date"] == "2026-06-01"
    assert alert["end_date"] == "2026-06-02"
    assert alert["duration_days"] == 2
    assert alert["weather_evidence_class"] == "FORECAST"
    assert alert["threshold_source"]["source_id"] == "approved_crop_reference"
    assert result["safety"]["official_emergency_warning"] is False


def test_missing_value_breaks_consecutive_run_and_is_not_zero():
    result = assess_weather_hazards(
        weather([
            record("2026-06-01", tmax=39),
            record("2026-06-02", tmax=None),
            record("2026-06-03", tmax=40),
        ]),
        [rule(minimum_consecutive_days=2)],
        crop_code="TOMATO",
        region_code="YE-HU",
    )
    assert result["status"] == "NO_CONFIGURED_THRESHOLD_TRIGGERED"
    assert result["alerts"] == []


def test_out_of_scope_crop_is_not_evaluated():
    result = assess_weather_hazards(
        weather([record("2026-06-01", tmax=42)]),
        [rule(minimum_consecutive_days=1)],
        crop_code="ONION",
        region_code="YE-HU",
    )
    assert result["status"] == "NOT_ASSESSED"
    assert result["rules_not_assessed"][0]["status"] == "NOT_APPLICABLE"


def test_flash_flood_is_never_inferred_from_daily_rainfall():
    result = assess_weather_hazards(
        weather([record("2026-06-01", rain=250)]),
        [],
        crop_code="TOMATO",
        region_code="YE-HU",
    )
    assert result["hazards_not_assessed"]["flash_flood"]["status"] == "NOT_ASSESSED"


def test_missing_weather_variable_does_not_create_zero_filled_alert():
    units = {"temperature_2m_min": "°C"}
    result = assess_weather_hazards(
        weather([record("2026-06-01", tmin=1)], units=units),
        [rule()],
        crop_code="TOMATO",
        region_code="YE-HU",
    )
    assert result["status"] == "NOT_ASSESSED"
    assert result["rules_not_assessed"][0]["reason"] == "REQUIRED_WEATHER_VARIABLE_OR_UNIT_UNAVAILABLE"


@pytest.mark.parametrize("bad_rule", [
    rule(unit="mm"),
    rule(operator="approx"),
    rule(severity="CRITICAL"),
    rule(source={"source_id": "x"}),
    rule(applicability={"crop_codes": [], "region_code": "YE-HU"}),
])
def test_invalid_or_uncited_rule_is_rejected(bad_rule):
    with pytest.raises(WeatherHazardAssessmentError):
        assess_weather_hazards(
            weather([record("2026-06-01", tmax=40)]),
            [bad_rule],
            crop_code="TOMATO",
            region_code="YE-HU",
        )


def test_weather_dates_must_be_contiguous():
    with pytest.raises(WeatherHazardAssessmentError):
        assess_weather_hazards(
            weather([
                record("2026-06-01", tmax=40),
                record("2026-06-03", tmax=41),
            ]),
            [rule(minimum_consecutive_days=1)],
            crop_code="TOMATO",
            region_code="YE-HU",
        )


def test_physical_weather_values_are_validated():
    with pytest.raises(WeatherHazardAssessmentError):
        assess_weather_hazards(
            weather([record("2026-06-01", tmax=20, tmin=25)]),
            [rule(minimum_consecutive_days=1)],
            crop_code="TOMATO",
            region_code="YE-HU",
        )

def test_hazard_type_must_use_its_scientifically_associated_variable():
    with pytest.raises(WeatherHazardAssessmentError):
        assess_weather_hazards(
            weather([record("2026-06-01", tmin=1)]),
            [rule(hazard_type="FROST_SCREEN", variable="temperature_2m_max")],
            crop_code="TOMATO",
            region_code="YE-HU",
        )

def test_empty_rule_set_is_not_reported_as_no_hazard():
    result = assess_weather_hazards(
        weather([record("2026-06-01", tmax=30)]),
        [],
        crop_code="TOMATO",
        region_code="YE-HU",
    )
    assert result["status"] == "NO_THRESHOLD_RULES_CONFIGURED"
    assert result["assessed_rule_count"] == 0


def test_invalid_weather_timezone_is_rejected():
    data = weather([record("2026-06-01", tmax=30)])
    data["timezone"] = "Not/A_Real_Zone"
    with pytest.raises(WeatherHazardAssessmentError):
        assess_weather_hazards(
            data,
            [rule(minimum_consecutive_days=1)],
            crop_code="TOMATO",
            region_code="YE-HU",
        )
