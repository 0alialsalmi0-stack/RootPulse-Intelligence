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



def test_red_palm_weevil_returns_hadhramout_historical_context_only_after_verified_capture():
    result = assess_red_palm_weevil_surveillance([
        {
            "observation_type": "verified_species_trap_capture",
            "species_identified": True,
            "source_reference": "verified pheromone trap log",
            "observed_on": "2025-03-15",
            "region_code": "WADI_HADHRAMOUT_SEIYUN_SHIBAM_AL_QATEEN",
            "cultivar_name": "Khalas",
            "tree_age_years": 8,
        }
    ])
    assert result["status"] == "REFERRAL_REQUIRED"
    context = result["referrals"][0]["local_reference_context"]
    assert context["historical_cultivar_sample_infestation_percent"] == 11.67
    assert context["seasonal_activity_context"] == "MARCH_MONTH_CONTAINS_REPORTED_MID_MONTH_PEAK_NOT_A_DAILY_FORECAST"
    assert context["cultivar_rate_is_current_farm_risk"] is False


def test_bactrocera_zonata_uses_lahij_host_and_season_context_only_when_species_confirmed():
    from crop_health_screening import assess_bactrocera_zonata_surveillance
    result = assess_bactrocera_zonata_surveillance(
        crop_code="MANGO",
        region_code="LAHIJ_GOVERNORATE",
        observed_on="2026-09-10",
        trap_capture_count=5,
        species_identified=True,
        source_reference="identified methyl-eugenol trap log",
    )
    assert result["status"] == "VERIFIED_TRAP_SURVEILLANCE_TRIGGER"
    assert result["historical_host_ripening_month_context"] is True
    assert result["historical_peak_capture_month_context"] is True
    assert result["disease_or_pest_probability"] is None
    unconfirmed = assess_bactrocera_zonata_surveillance(
        crop_code="GUAVA",
        region_code="LAHIJ_GOVERNORATE",
        observed_on="2026-09-10",
        trap_capture_count=5,
        species_identified=False,
        source_reference="unidentified trap capture",
    )
    assert unconfirmed["status"] == "NOT_ASSESSED_SPECIES_UNCONFIRMED"
    assert unconfirmed["referral_required"] is False


def test_coffee_khariz_label_requires_confirmed_cause_and_separates_dieback():
    from crop_health_screening import assess_yemen_coffee_berry_moth_differential
    ambiguous = assess_yemen_coffee_berry_moth_differential(
        region_code="YEMEN_IBB_PROJECT_AREA",
        local_symptom_label="Khariz",
        verified_cause=None,
        source_reference="farmer report",
    )
    assert ambiguous["status"] == "NOT_ASSESSED_AMBIGUOUS_LOCAL_SYMPTOM"
    moth = assess_yemen_coffee_berry_moth_differential(
        region_code="YEMEN_IBB_PROJECT_AREA",
        local_symptom_label="Khariz",
        verified_cause="COFFEE_BERRY_MOTH",
        source_reference="laboratory and field diagnostic report",
    )
    assert moth["status"] == "CONFIRMED_CAUSE_REQUIRES_PLANT_PROTECTION_FOLLOWUP"
    assert moth["pesticide_recommendation"] is False
    dieback = assess_yemen_coffee_berry_moth_differential(
        region_code="YEMEN_SANAA_PROJECT_AREA",
        local_symptom_label="Khariz",
        verified_cause="DIEBACK_NUTRIENT_DEFICIENCY",
        source_reference="agronomic field report",
    )
    assert dieback["status"] == "NON_PEST_AGRONOMIC_DIFFERENTIAL"


def test_sorghum_early_pest_window_is_not_a_diagnosis_or_treatment_threshold():
    from crop_health_screening import assess_sorghum_early_pest_surveillance
    window = assess_sorghum_early_pest_surveillance(
        region_code="FORMER_PDR_YEMEN_STUDY_SCOPE",
        days_after_sowing=14,
    )
    assert window["status"] == "EARLY_STAGE_SURVEILLANCE_WINDOW_REPORTED"
    assert window["diagnosis"] is False
    confirmed = assess_sorghum_early_pest_surveillance(
        region_code="FORMER_PDR_YEMEN_STUDY_SCOPE",
        days_after_sowing=14,
        observed_species="Chilo partellus",
        field_observation_reference="extension officer report",
    )
    assert confirmed["status"] == "VERIFIED_PEST_OBSERVATION_REQUIRES_REFERRAL"
    assert confirmed["referral_required"] is True
