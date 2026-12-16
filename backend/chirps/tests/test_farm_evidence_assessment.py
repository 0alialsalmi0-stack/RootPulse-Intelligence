import pytest

from farm_evidence_assessment import (
    FarmEvidenceAssessmentError,
    assess_farm_evidence,
)


def valid_bundle():
    return {
        "farm": {"farm_id": "farm-01", "crop_code": "TOMATO", "timezone": "Asia/Aden"},
        "assessment_date": "2026-12-17",
        "weather": {
            "source_id": "open_meteo_forecast",
            "evidence_class": "FORECAST",
            "valid_date": "2026-12-17",
            "et0_mm_day": 5.2,
        },
        "water_balance": {
            "state_date": "2026-12-17",
            "continuity_status": "CONTINUOUS",
            "depletion_mm": 62,
            "total_available_water_mm": 100,
            "readily_available_water_mm": 50,
        },
        "operations": [],
        "sentinel2": {
            "source_id": "sentinel2_l2a_scene_01",
            "acquired_at": "2026-12-14T10:20:00Z",
            "status": "USABLE_SURFACE_INDICATORS",
            "valid_pixel_count": 40,
            "valid_pixel_fraction": 0.8,
            "ndvi_median": 0.61,
            "ndmi_median": 0.18,
        },
        "wapor": {
            "source_id": "wapor_l1_rsm_2026_12",
            "period_end": "2026-12-15",
            "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
            "relative_moisture_percent": 42,
            "valid_pixel_count": 4,
            "valid_pixel_fraction": 0.75,
            "spatial_resolution_m": 300,
            "not_direct_root_zone_measurement": True,
        },
        "calendar": {
            "source_id": "fao_yemen_calendar_2018",
            "crop_code": "TOMATO",
            "zone_id": "HADHRAMAUT_EASTERN_PLATEAU",
            "growth_stage_code": "MID_SEASON",
            "date_precision": "MONTH",
            "evidence_class": "HISTORICAL_REFERENCE",
        },
    }


def test_aligns_all_sources_to_one_farm_and_keeps_roles_distinct():
    result = assess_farm_evidence(valid_bundle())
    assert result["farm_id"] == "farm-01"
    assert result["assessment_status"] == "ROOT_ZONE_BALANCE_AT_TRIGGER"
    assert result["available_evidence_count"] == 5
    assert result["evidence"]["weather"]["evidence_class"] == "FORECAST"
    assert result["evidence"]["sentinel2"]["role"] == "VEGETATION_AND_SURFACE_SPECTRAL_INDICATORS"
    assert result["evidence"]["wapor"]["role"] == "REMOTE_SENSING_RELATIVE_MOISTURE"
    assert result["cross_source_policy"]["provider_values_averaged"] is False
    assert result["cross_source_policy"]["operational_irrigation_instruction_allowed"] is False


def test_operation_after_water_balance_state_requires_replay():
    payload = valid_bundle()
    payload["water_balance"]["state_date"] = "2026-12-16"
    payload["operations"] = [{
        "type": "IRRIGATION",
        "occurred_at": "2026-12-17T06:00:00+03:00",
    }]
    result = assess_farm_evidence(payload)
    assert result["assessment_status"] == "BALANCE_REPLAY_REQUIRED"
    assert result["evidence"]["root_zone_water_balance"]["available"] is False
    assert result["evidence"]["root_zone_water_balance"]["reason"] == "FARM_OPERATIONS_AFTER_BALANCE_STATE"


def test_stale_or_wrong_date_weather_is_not_marked_available():
    payload = valid_bundle()
    payload["weather"]["valid_date"] = "2026-12-16"
    result = assess_farm_evidence(payload)
    assert result["evidence"]["weather"]["available"] is False
    assert result["evidence"]["weather"]["reason"] == "WEATHER_DATE_MISMATCH"


def test_discontinuous_balance_never_drives_status():
    payload = valid_bundle()
    payload["water_balance"]["continuity_status"] = "GAP"
    result = assess_farm_evidence(payload)
    assert result["assessment_status"] == "INSUFFICIENT_ROOT_ZONE_STATE"
    assert result["evidence"]["root_zone_water_balance"]["available"] is False


def test_low_spatial_support_satellite_and_wapor_are_not_usable():
    payload = valid_bundle()
    payload["sentinel2"]["status"] = "INSUFFICIENT_VALID_PIXELS"
    payload["sentinel2"]["valid_pixel_count"] = 0
    payload["sentinel2"]["valid_pixel_fraction"] = 0
    payload["wapor"]["valid_pixel_count"] = 2
    result = assess_farm_evidence(payload)
    assert result["evidence"]["sentinel2"]["available"] is False
    assert result["evidence"]["wapor"]["available"] is False


def test_wapor_cannot_be_mislabelled_as_direct_root_zone_measurement():
    payload = valid_bundle()
    payload["wapor"]["not_direct_root_zone_measurement"] = False
    result = assess_farm_evidence(payload)
    assert result["evidence"]["wapor"]["available"] is False


def test_calendar_for_another_crop_is_excluded():
    payload = valid_bundle()
    payload["calendar"]["crop_code"] = "WHEAT"
    result = assess_farm_evidence(payload)
    assert result["evidence"]["crop_calendar"]["available"] is False
    assert result["evidence"]["crop_calendar"]["reason"] == "CALENDAR_CROP_MISMATCH"


def test_rejects_timezone_naive_farm_operation_timestamp():
    payload = valid_bundle()
    payload["operations"] = [{
        "type": "IRRIGATION",
        "occurred_at": "2026-12-17T06:00:00",
    }]
    with pytest.raises(FarmEvidenceAssessmentError, match="timezone"):
        assess_farm_evidence(payload)


def test_rejects_invalid_water_balance_relationships():
    payload = valid_bundle()
    payload["water_balance"]["depletion_mm"] = 110
    with pytest.raises(FarmEvidenceAssessmentError, match="cannot exceed TAW"):
        assess_farm_evidence(payload)



def test_operation_replay_uses_farm_local_date_not_utc_date():
    payload = valid_bundle()
    payload["water_balance"]["state_date"] = "2026-12-16"
    # 22:30 UTC on Dec 16 is already Dec 17 in the farm's Asia/Aden timezone.
    payload["operations"] = [{
        "type": "IRRIGATION",
        "occurred_at": "2026-12-16T22:30:00Z",
    }]
    result = assess_farm_evidence(payload)
    assert result["assessment_status"] == "BALANCE_REPLAY_REQUIRED"
    assert result["evidence"]["root_zone_water_balance"]["reason"] == "FARM_OPERATIONS_AFTER_BALANCE_STATE"
