import pytest

from crop_health_screening import (
    CropHealthScreeningError,
    assess_date_palm_graphiola_context,
    assess_red_palm_weevil_surveillance,
)


SOURCE = {"source_id": "local_station_01", "evidence_class": "MEASURED"}


def test_graphiola_is_context_screen_not_diagnosis():
    result = assess_date_palm_graphiola_context(
        [
            {"date": "2026-06-01", "air_temperature_c": 34, "heavy_dew_or_leaf_wetness_observed": True},
            {"date": "2026-06-02", "air_temperature_c": 30, "heavy_dew_or_leaf_wetness_observed": True},
            {"date": "2026-06-03", "air_temperature_c": 35, "heavy_dew_or_leaf_wetness_observed": False},
        ],
        region_code="YEMEN_SOUTHERN_COASTAL_PLAINS",
        cultivar_name="Shahree",
        source=SOURCE,
        tree_age_years=70,
    )
    assert result["status"] == "CONTEXT_SCREEN_COMPLETED"
    assert result["environmental_context_match_days"] == 1
    assert result["cultivar_response_context"] == "HIGHER_SUSCEPTIBILITY_REPORTED_IN_ONE_LOCAL_STUDY"
    assert result["tree_age_years"] == 70.0
    assert result["tree_age_context"].startswith("AGE_ASSOCIATION_REPORTED")
    assert result["disease_probability"] is None
    assert result["diagnosis"] is False


def test_graphiola_refuses_region_transfer():
    result = assess_date_palm_graphiola_context(
        [{"date": "2026-06-01", "air_temperature_c": 34, "heavy_dew_or_leaf_wetness_observed": True}],
        region_code="YEMEN_HIGHLANDS",
        cultivar_name=None,
        source=SOURCE,
    )
    assert result["status"] == "OUTSIDE_STUDY_REGION"
    assert result["environmental_context_matches"] is None


def test_graphiola_missing_dew_is_not_assumed_dry():
    result = assess_date_palm_graphiola_context(
        [{"date": "2026-06-01", "air_temperature_c": 34, "heavy_dew_or_leaf_wetness_observed": None}],
        region_code="YEMEN_SOUTHERN_COASTAL_PLAINS",
        cultivar_name=None,
        source=SOURCE,
    )
    assert result["status"] == "NOT_ASSESSED_MISSING_DEW_OR_LEAF_WETNESS"
    assert result["evaluated_days"] == 0


def test_graphiola_rejects_gapped_daily_series():
    with pytest.raises(CropHealthScreeningError, match="continuous"):
        assess_date_palm_graphiola_context(
            [
                {"date": "2026-06-01", "air_temperature_c": 34, "heavy_dew_or_leaf_wetness_observed": True},
                {"date": "2026-06-03", "air_temperature_c": 34, "heavy_dew_or_leaf_wetness_observed": True},
            ],
            region_code="YEMEN_SOUTHERN_COASTAL_PLAINS",
            cultivar_name=None,
            source=SOURCE,
        )


def test_red_palm_weevil_requires_verified_field_evidence():
    result = assess_red_palm_weevil_surveillance([
        {"observation_type": "unverified_photo", "observed_on": "2026-06-01", "source_reference": "farmer"},
        {"observation_type": "verified_species_trap_capture", "species_identified": False,
         "observed_on": "2026-06-02", "source_reference": "trap_02"},
        {"observation_type": "official_plant_protection_report", "observed_on": "2026-06-03",
         "source_reference": "report_123"},
    ])
    assert result["status"] == "REFERRAL_REQUIRED"
    assert result["verified_observation_count"] == 1
    assert result["diagnosis"] is False
    assert result["weather_only_prediction"] is False


def test_red_palm_weevil_does_not_trigger_from_weather_or_unverified_reports():
    result = assess_red_palm_weevil_surveillance([
        {"observation_type": "weather_suitable", "observed_on": "2026-06-01", "source_reference": "forecast"},
    ])
    assert result["status"] == "NO_VERIFIED_SURVEILLANCE_TRIGGER"
    assert result["verified_observation_count"] == 0
