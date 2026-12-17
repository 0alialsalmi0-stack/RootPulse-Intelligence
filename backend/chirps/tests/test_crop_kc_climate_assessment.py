import pytest

from crop_kc_climate_assessment import assess_climate_adjusted_crop_coefficients


def stage_context(
    *,
    mid_status="COMPLETE_STAGE_PERIOD",
    late_status="COMPLETE_STAGE_PERIOD",
    mid_rh=30.0,
    mid_wind=4.0,
    late_rh=45.0,
    late_wind=2.67,
):
    def stage(status, rh, wind, code):
        complete = status == "COMPLETE_STAGE_PERIOD"
        return {
            "status": status,
            "stage_code": code,
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "MODEL_ESTIMATE",
            "stage_period": {
                "start_date": "2026-01-01",
                "observed_through_date": "2026-02-01",
                "expected_observed_day_count": 40 if complete else 10,
                "valid_day_count": 40 if complete else 10,
                "coverage_fraction": 1.0,
            },
            "stage_mean_inputs": (
                {
                    "relative_humidity_2m_min_stage_mean_percent": rh,
                    "wind_speed_10m_mean_stage_mean_m_s": wind,
                    "valid_day_count": 40,
                } if complete else None
            ),
            "provisional_stage_to_date_means": (
                {
                    "relative_humidity_2m_min_stage_mean_percent": rh,
                    "wind_speed_10m_mean_stage_mean_m_s": wind,
                    "valid_day_count": 10,
                } if not complete else None
            ),
            "operational_use_allowed": False,
        }

    return {
        "mid_season": stage(mid_status, mid_rh, mid_wind, "MID_SEASON"),
        "late_season": stage(late_status, late_rh, late_wind, "LATE_SEASON"),
        "operational_use_allowed": False,
    }


def test_tomato_uses_complete_separate_mid_and_late_stage_means():
    result = assess_climate_adjusted_crop_coefficients(
        "TOMATO",
        stage_context(),
    )

    assert result["status"] == "FULLY_ADJUSTED"
    assert result["mid_season_status"] == "ADJUSTED"
    assert result["late_season_status"] == "ADJUSTED"
    assert result["adjustment"]["equation_kc_mid"] == "FAO56_REV1_2025_EQ_6_16"
    assert result["adjustment"]["equation_kc_end"] == "FAO56_REV1_2025_EQ_6_19"
    assert result["reference_parameters"]["kc_mid"] == {"min": 1.1, "max": 1.15}
    assert result["reference_parameters"]["height_m"] == {"min": 0.6, "max": 1.5}
    assert result["reference_parameters"]["range_semantics"] == (
        "INDEPENDENT_CROSS_PRODUCT_ENVELOPE_ACROSS_REFERENCE_SCENARIOS"
    )
    assert result["adjustment"]["operational_use_allowed"] is False
    assert result["operational_use_allowed"] is False
    assert result["reference_only"] is True


def test_provisional_mid_season_mean_cannot_adjust_kcmid():
    result = assess_climate_adjusted_crop_coefficients(
        "TOMATO",
        stage_context(mid_status="PROVISIONAL_STAGE_TO_DATE"),
    )

    assert result["status"] == "MID_SEASON_CLIMATE_NOT_COMPLETE"
    assert result["adjustment"] is None
    assert result["mid_season_status"] == "PROVISIONAL_STAGE_TO_DATE"
    assert result["operational_use_allowed"] is False


def test_complete_mid_but_provisional_late_stage_adjusts_only_kcmid():
    result = assess_climate_adjusted_crop_coefficients(
        "TOMATO",
        stage_context(late_status="PROVISIONAL_STAGE_TO_DATE"),
    )

    assert result["status"] == "PARTIALLY_ADJUSTED"
    assert result["mid_season_status"] == "ADJUSTED"
    assert result["late_season_status"] == "LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY"
    assert result["adjustment"]["kc_mid_adjusted_range"] is not None
    assert result["adjustment"]["kc_end_adjusted_range"] is None
    assert result["adjustment"]["kc_end_adjustment_status"] == (
        "LATE_SEASON_STAGE_MEAN_CLIMATE_INPUTS_MISSING"
    )


def test_kc_end_at_or_below_threshold_does_not_require_late_climate_mean():
    result = assess_climate_adjusted_crop_coefficients(
        "SORGHUM_GRAIN",
        stage_context(late_status="PROVISIONAL_STAGE_TO_DATE"),
    )

    assert result["status"] == "FULLY_ADJUSTED"
    assert result["late_season_status"] == "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45"
    assert result["adjustment"]["kc_end_adjusted_range"] == {
        "min": 0.45, "max": 0.45, "units": "dimensionless"
    }


def test_crop_height_reference_outside_equation_domain_blocks_adjustment():
    result = assess_climate_adjusted_crop_coefficients(
        "DATE_PALM",
        stage_context(),
    )

    assert result["status"] == "CROP_HEIGHT_REFERENCE_OUTSIDE_KCMID_DOMAIN"
    assert result["adjustment"] is None
    assert result["operational_use_allowed"] is False


def test_out_of_fao56_climate_range_does_not_produce_adjusted_kc():
    result = assess_climate_adjusted_crop_coefficients(
        "TOMATO",
        stage_context(mid_rh=15.0),
    )

    assert result["status"] == "CLIMATE_ADJUSTMENT_INPUTS_OUTSIDE_FAO56_DOMAIN"
    assert result["adjustment"] is None


def test_unsupported_crop_is_not_given_a_synthetic_kc_reference():
    result = assess_climate_adjusted_crop_coefficients(
        "UNKNOWN_CROP",
        stage_context(),
    )

    assert result["status"] == "UNSUPPORTED_CROP"
    assert result["reference_parameters"] is None
    assert result["adjustment"] is None


def test_complete_climate_evidence_must_have_valid_source_and_stage_semantics():
    context = stage_context()
    context["mid_season"]["source_id"] = "unknown_provider"

    result = assess_climate_adjusted_crop_coefficients("TOMATO", context)

    assert result["status"] == "MID_SEASON_CLIMATE_NOT_COMPLETE"
    assert result["mid_season_status"] == "PROVENANCE_NOT_USABLE"
    assert result["adjustment"] is None

def test_claimed_complete_stage_with_partial_coverage_is_rejected():
    context = stage_context()
    context["mid_season"]["stage_period"]["coverage_fraction"] = 0.95
    context["mid_season"]["stage_period"]["expected_observed_day_count"] = 40
    context["mid_season"]["stage_period"]["valid_day_count"] = 38

    result = assess_climate_adjusted_crop_coefficients("TOMATO", context)

    assert result["status"] == "MID_SEASON_CLIMATE_NOT_COMPLETE"
    assert result["mid_season_status"] == "PROVENANCE_NOT_USABLE"
    assert result["adjustment"] is None
