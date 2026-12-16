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


def valid_soilgrids():
    depths = (
        "0-5cm", "5-15cm", "15-30cm",
        "30-60cm", "60-100cm", "100-200cm",
    )
    def property_data(interpretation, values):
        return {
            "interpretation": interpretation,
            "units": "m3/m3",
            "depth_intervals": {
                depth: {
                    "status": "AVAILABLE",
                    "quantiles": {
                        quantile: {
                            "status": "AVAILABLE",
                            "value_m3_m3": value,
                        }
                        for quantile, value in zip(
                            ("Q0.05", "Q0.5", "Q0.95"), values
                        )
                    },
                }
                for depth in depths
            },
        }

    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "dataset_version": "2.0",
        "evidence_class": "MODEL_ESTIMATE",
        "geometry_type": "Point",
        "spatial_resolution": "Read from WCS GeoTIFF",
        "operational_recommendation_allowed": False,
        "properties": {
            "wv0033": property_data(
                "field_capacity_reference_at_33_kPa", (0.20, 0.30, 0.40)
            ),
            "wv1500": property_data(
                "wilting_point_reference_at_1500_kPa", (0.10, 0.15, 0.20)
            ),
        },
        "hydraulic_consistency_by_depth": {
            depth: {
                "status": "CONSISTENT_WV0033_ABOVE_WV1500",
                "wv0033_q50_m3_m3": 0.30,
                "wv1500_q50_m3_m3": 0.15,
            }
            for depth in depths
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

def test_soilgrids_quantiles_are_assessed_as_static_references_not_measurements():
    payload = valid_bundle()
    payload["soilgrids"] = valid_soilgrids()

    result = assess_farm_evidence(payload)
    soil = result["evidence"]["soilgrids"]

    assert result["available_evidence_count"] == 6
    assert soil["available"] is True
    assert soil["status"] == "AVAILABLE"
    assert soil["usable_depth_count"] == 6
    assert soil["role"] == "STATIC_SOIL_WATER_RETENTION_REFERENCE"
    assert soil["depth_profiles"]["30-60cm"]["field_capacity_reference_33kPa_m3_m3"]["Q0.5"] == 0.30
    assert soil["depth_profiles"]["30-60cm"]["wilting_point_reference_1500kPa_m3_m3"]["Q0.5"] == 0.15
    assert soil["root_zone_taw_calculated"] is False
    assert soil["root_zone_hydraulic_reference_ready"] is False
    assert result["cross_source_policy"]["soilgrids_used_as_field_measurement"] is False
    assert result["cross_source_policy"]["root_zone_taw_derived_from_soilgrids"] is False
    assert result["evidence"]["soil_capacity_reference"]["status"] == "REFERENCE_ENVELOPE_AVAILABLE"
    assert result["evidence"]["soil_capacity_reference"]["operational_use_allowed"] is False


def test_partial_soilgrids_depth_coverage_is_not_reported_as_complete():
    payload = valid_bundle()
    soil = valid_soilgrids()
    soil["properties"]["wv1500"]["depth_intervals"]["100-200cm"]["status"] = "UNAVAILABLE"
    for item in soil["properties"]["wv1500"]["depth_intervals"]["100-200cm"]["quantiles"].values():
        item["status"] = "NO_VALID_PIXELS"
        item["value_m3_m3"] = None
    soil["hydraulic_consistency_by_depth"]["100-200cm"]["status"] = "INCOMPLETE"
    payload["soilgrids"] = soil

    assessment = assess_farm_evidence(payload)
    result = assessment["evidence"]["soilgrids"]

    assert result["status"] == "PARTIAL"
    assert result["usable_depth_count"] == 5
    assert result["depth_profiles"]["100-200cm"]["available"] is False
    assert assessment["evidence"]["soil_capacity_reference"]["status"] == (
        "PARTIAL_REFERENCE_ENVELOPE"
    )
    assert assessment["evidence"]["soil_capacity_reference"]["outer_sensitivity_envelope"]["upper_taw_mm"] is None


def test_soilgrids_physical_conflicts_are_retained_but_not_used():
    payload = valid_bundle()
    soil = valid_soilgrids()
    soil["hydraulic_consistency_by_depth"]["30-60cm"]["status"] = "PHYSICALLY_INCONSISTENT"
    payload["soilgrids"] = soil

    assessment = assess_farm_evidence(payload)
    result = assessment["evidence"]["soilgrids"]

    assert result["status"] == "PARTIAL"
    assert result["hydraulic_conflict_depth_count"] == 1
    assert result["depth_profiles"]["30-60cm"]["available"] is False
    assert assessment["evidence"]["soil_capacity_reference"]["status"] == (
        "REFERENCE_ENVELOPE_UNAVAILABLE"
    )


def test_soilgrids_quantile_order_and_physical_consistency_are_validated():
    payload = valid_bundle()
    soil = valid_soilgrids()
    soil["properties"]["wv0033"]["depth_intervals"]["0-5cm"]["quantiles"]["Q0.05"]["value_m3_m3"] = 0.35
    payload["soilgrids"] = soil

    with pytest.raises(FarmEvidenceAssessmentError, match="quantiles are not ordered"):
        assess_farm_evidence(payload)


def test_soilgrids_cannot_be_promoted_to_measured_or_operational_evidence():
    payload = valid_bundle()
    soil = valid_soilgrids()
    soil["evidence_class"] = "MEASURED"
    payload["soilgrids"] = soil

    with pytest.raises(FarmEvidenceAssessmentError, match="MODEL_ESTIMATE"):
        assess_farm_evidence(payload)

    soil["evidence_class"] = "MODEL_ESTIMATE"
    soil["operational_recommendation_allowed"] = True
    with pytest.raises(FarmEvidenceAssessmentError, match="cannot authorize"):
        assess_farm_evidence(payload)
