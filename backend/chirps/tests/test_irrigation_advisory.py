from datetime import datetime, timedelta, timezone

import pytest

from irrigation_advisory import (
    IrrigationAdvisoryError,
    calculate_daily_irrigation_advisory,
    create_evidence_attestation,
)


SECRET = "rootpulse-test-signing-secret-32-bytes-minimum"


@pytest.fixture(autouse=True)
def configure_evidence_signing(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET", SECRET)
    monkeypatch.setenv("ROOTPULSE_EVIDENCE_APPROVED_ISSUERS", "authorized-agronomist-test,authorized-agronomist-api-test")


def valid_payload():
    payload = {
        "crop_code": "TOMATO",
        "cultivar": "local-test-cultivar",
        "growth_stage_code": "MID_SEASON",
        "management_scenario_id": "fresh_market",
        "management_context": {"crop_height_m": 0.6},
        "et0_mm_day": 5.0,
        "kc": 1.0,
        "p_at_et0_5": 0.5,
        "field_capacity": 0.30,
        "wilting_point": 0.15,
        "effective_root_depth_m": 0.8,
        "effective_soil_depth_m": 1.0,
        "field_area_ha": 1.0,
        "previous_depletion_mm": 55.0,
        "effective_rainfall_mm": 0.0,
        "net_irrigation_applied_mm": 0.0,
        "application_efficiency": 0.85,
        "infiltration_rate_mm_hour": 20.0,
        "application_rate_mm_hour": 10.0,
        "total_flow_rate_m3_hour": 10.0,
        "freshness": "FRESH",
        "evidence_quality": {
            "et0": "LOCALLY_VALIDATED",
            "kc": "LOCALLY_VALIDATED",
            "p": "FAO_REFERENCE_REVIEWED",
            "soil_water": "LAB_MEASURED",
            "root_depth": "FIELD_MEASURED",
            "initial_depletion": "CONTINUOUS_BALANCE_TRACKED",
            "effective_rainfall": "MEASURED_EFFECTIVE",
            "field_area": "SURVEYED",
            "application_efficiency": "FIELD_MEASURED",
            "infiltration_rate": "FIELD_MEASURED",
            "application_rate": "FIELD_MEASURED",
            "flow_rate": "FIELD_MEASURED",
            "salinity": "ASSESSED",
            "drainage": "ADEQUATE_ASSESSED",
        },
        "source_ids": {
            "et0": "farm_weather_station_01_validation_001",
            "crop_coefficient": "local_extension_validation_2026",
            "depletion_fraction": "FAO56_REV1_2025_TABLE_8_1",
            "soil": "soil_lab_report_001",
            "root_depth": "field_profile_001",
            "initial_depletion": "soil_moisture_log_001",
            "effective_rainfall": "rain_gauge_runoff_balance_001",
            "field_area": "survey_001",
            "irrigation_system": "flow_test_001",
            "salinity": "water_soil_lab_001",
            "drainage": "field_drainage_assessment_001",
            "flow_rate": "flow_test_001",
        },
    }
    now = datetime.now(timezone.utc)
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=now.isoformat(),
        expires_at_utc=(now + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    return payload


def test_validated_inputs_and_signed_attestation_produce_operational_instruction():
    result = calculate_daily_irrigation_advisory(valid_payload())
    assert result["operational_recommendation_allowed"] is True
    assert result["recommendation_status"] == "IRRIGATION_REQUIRED"
    assert result["root_zone"]["total_available_water_mm"] == pytest.approx(120.0)
    assert result["root_zone"]["readily_available_water_mm"] == pytest.approx(60.0)
    assert result["root_zone"]["end_of_day_depletion_mm"] == pytest.approx(60.0)
    assert result["irrigation"]["net_refill_depth_mm"] == pytest.approx(60.0)
    assert result["irrigation"]["gross_application_depth_mm"] == pytest.approx(60 / 0.85)
    assert result["irrigation"]["gross_volume_m3"] == pytest.approx((60 / 0.85) * 10)
    assert result["irrigation"]["runtime_hours"] == pytest.approx((60 / 0.85) * 10 / 10)
    assert result["provenance"]["trusted_attestation_verified"] is True


def test_forecast_or_reference_inputs_break_signed_evidence_subject():
    payload = valid_payload()
    payload["evidence_quality"]["et0"] = "ESTIMATED"
    payload["evidence_quality"]["kc"] = "REFERENCE"
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False
    assert result["recommendation_status"] == "BLOCKED_BY_EVIDENCE"
    assert result["instruction"] is None
    assert result["irrigation"]["runtime_hours"] is None


def test_stale_data_blocks_operational_instruction():
    payload = valid_payload()
    payload["freshness"] = "STALE"
    result = calculate_daily_irrigation_advisory(payload)
    assert "weather_or_input_freshness_not_fresh" in result["blocking_reasons"]


def test_raw_rainfall_is_not_accepted_as_effective_rainfall_evidence():
    payload = valid_payload()
    payload["evidence_quality"]["effective_rainfall"] = "RAW_PRECIPITATION"
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False


def test_application_rate_above_infiltration_blocks_release():
    payload = valid_payload()
    payload["application_rate_mm_hour"] = 25.0
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False
    assert "application_rate_exceeds_measured_infiltration_rate" in result["blocking_reasons"]


def test_root_depth_cannot_exceed_effective_soil_depth():
    payload = valid_payload()
    payload["effective_root_depth_m"] = 1.2
    with pytest.raises(IrrigationAdvisoryError):
        calculate_daily_irrigation_advisory(payload)


def test_adjusted_p_and_stress_coefficient_follow_fao56():
    payload = valid_payload()
    payload["previous_depletion_mm"] = 90.0
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=datetime.now(timezone.utc).isoformat(),
        expires_at_utc=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(payload)
    assert result["root_zone"]["adjusted_depletion_fraction_p"] == pytest.approx(0.5)
    assert result["crop_water"]["ks_water_stress"] == pytest.approx(0.5)


@pytest.mark.parametrize("key,value", [
    ("et0_mm_day", float("nan")),
    ("kc", -0.1),
    ("field_capacity", 0.1),
    ("application_efficiency", 0.0),
    ("effective_rainfall_mm", -1),
    ("field_area_ha", 0),
])
def test_invalid_values_are_rejected(key, value):
    payload = valid_payload()
    payload[key] = value
    with pytest.raises(IrrigationAdvisoryError):
        calculate_daily_irrigation_advisory(payload)


def test_missing_source_identifier_is_rejected():
    payload = valid_payload()
    payload["source_ids"].pop("soil")
    with pytest.raises(IrrigationAdvisoryError):
        calculate_daily_irrigation_advisory(payload)


def test_missing_evidence_blocks_operational_release():
    payload = valid_payload()
    payload["evidence_quality"].pop("salinity")
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False
    assert "salinity_evidence_not_operationally_valid" in result["blocking_reasons"]


def test_flow_runtime_is_not_exposed_without_measured_flow():
    payload = valid_payload()
    payload["evidence_quality"]["flow_rate"] = "USER_ENTERED_UNVERIFIED"
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=datetime.now(timezone.utc).isoformat(),
        expires_at_utc=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(payload)
    assert result["irrigation"]["runtime_hours"] is None


def test_missing_or_forged_attestation_never_releases_operational_instruction(monkeypatch):
    payload = valid_payload()
    payload["evidence_attestation"]["signature"] = "0" * 64
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False
    assert "trusted_server_side_evidence_attestation_missing_or_invalid" in result["blocking_reasons"]

    monkeypatch.delenv("ROOTPULSE_EVIDENCE_SIGNING_SECRET")
    payload = valid_payload()
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False


def test_attestation_expires():
    payload = valid_payload()
    old = datetime.now(timezone.utc) - timedelta(days=3)
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=(old - timedelta(days=30)).isoformat(),
        expires_at_utc=(old - timedelta(days=1)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False


def test_extreme_depletion_cannot_remove_more_water_than_remains_in_root_zone():
    payload = valid_payload()
    payload.update({
        "et0_mm_day": 25.0,
        "kc": 2.5,
        "p_at_et0_5": 0.1,
        "field_capacity": 0.11,
        "wilting_point": 0.10,
        "effective_root_depth_m": 0.05,
        "effective_soil_depth_m": 0.1,
        "previous_depletion_mm": 0.49,
        "effective_rainfall_mm": 0.0,
        "net_irrigation_applied_mm": 0.0,
    })
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=datetime.now(timezone.utc).isoformat(),
        expires_at_utc=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(payload)
    assert result["root_zone"]["total_available_water_mm"] == pytest.approx(0.5)
    assert result["root_zone"]["end_of_day_depletion_mm"] <= 0.5
    assert result["crop_water"]["etc_actual_mm_day"] <= 0.01 + 1e-9


def test_unapproved_issuer_cannot_release_operational_advice():
    payload = valid_payload()
    payload["evidence_attestation"] = create_evidence_attestation(
        payload,
        issuer_id="unapproved-user",
        issued_at_utc=datetime.now(timezone.utc).isoformat(),
        expires_at_utc=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(payload)
    assert result["operational_recommendation_allowed"] is False
    assert "trusted_server_side_evidence_attestation_missing_or_invalid" in result["blocking_reasons"]


def test_farmer_instruction_is_arabic_and_contains_depth_volume_and_runtime():
    result = calculate_daily_irrigation_advisory(valid_payload())
    assert "حان موعد الري" in result["instruction"]
    assert "mm" in result["instruction"]
    assert "m³" in result["instruction"]
    assert "ساعة" in result["instruction"]
    assert result["recommendation_status_ar"] == "الري مطلوب"


def test_blocked_advisory_has_arabic_explanation_and_no_instruction():
    payload = valid_payload()
    payload["evidence_quality"]["et0"] = "ESTIMATED"
    result = calculate_daily_irrigation_advisory(payload)
    assert result["instruction"] is None
    assert result["blocking_message_ar"].startswith("لا تعتمد أي كمية أو مدة ري")
    assert result["blocking_reasons_ar"]


def test_blocked_advisory_redacts_all_actionable_irrigation_quantities():
    payload = valid_payload()
    payload["evidence_quality"]["et0"] = "ESTIMATED"
    result = calculate_daily_irrigation_advisory(payload)

    assert result["operational_recommendation_allowed"] is False
    assert result["quantitative_irrigation_outputs_released"] is False
    assert result["instruction"] is None
    assert result["root_zone"]["recommended_refill_mm"] is None
    assert result["root_zone"]["irrigation_triggered"] is None
    for field in (
        "net_refill_depth_mm",
        "gross_application_depth_mm",
        "net_volume_m3",
        "gross_volume_m3",
        "runtime_hours",
    ):
        assert result["irrigation"][field] is None
    assert result["irrigation"]["runtime_available"] is False



def test_recommended_refill_advances_next_day_depletion_without_double_counting():
    from irrigation_advisory import next_previous_depletion_mm

    day1 = calculate_daily_irrigation_advisory(valid_payload())
    root = day1["root_zone"]
    assert root["irrigation_triggered"] is True
    next_depletion = next_previous_depletion_mm(
        root["end_of_day_depletion_before_recommended_irrigation_mm"],
        day1["irrigation"]["net_refill_depth_mm"],
        root["total_available_water_mm"],
    )
    assert next_depletion == pytest.approx(0.0)

    day2 = valid_payload()
    day2["previous_depletion_mm"] = next_depletion
    day2["et0_mm_day"] = 5.0
    now = datetime.now(timezone.utc)
    day2["evidence_attestation"] = create_evidence_attestation(
        day2,
        issuer_id="authorized-agronomist-test",
        issued_at_utc=now.isoformat(),
        expires_at_utc=(now + timedelta(days=30)).isoformat(),
        secret=SECRET,
    )
    result = calculate_daily_irrigation_advisory(day2)
    assert result["root_zone"]["irrigation_triggered"] is False
    assert result["irrigation"]["net_refill_depth_mm"] == pytest.approx(0.0)


def test_no_applied_irrigation_does_not_reduce_next_day_depletion():
    from irrigation_advisory import next_previous_depletion_mm

    day1 = calculate_daily_irrigation_advisory(valid_payload())
    root = day1["root_zone"]
    next_depletion = next_previous_depletion_mm(
        root["end_of_day_depletion_before_recommended_irrigation_mm"],
        0.0,
        root["total_available_water_mm"],
    )
    assert next_depletion == pytest.approx(
        root["end_of_day_depletion_before_recommended_irrigation_mm"]
    )


def test_next_day_depletion_helper_rejects_invalid_values():
    from irrigation_advisory import next_previous_depletion_mm

    with pytest.raises(IrrigationAdvisoryError):
        next_previous_depletion_mm(-1.0, 0.0, 120.0)
    with pytest.raises(IrrigationAdvisoryError):
        next_previous_depletion_mm(60.0, "invalid", 120.0)
