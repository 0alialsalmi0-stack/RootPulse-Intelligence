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


def valid_historical_weather():
    from datetime import date, timedelta

    start = date(2026, 12, 1)
    records = []
    for offset in range(3):
        day = start + timedelta(days=offset)
        records.append({
            "date": day.isoformat(),
            "record_status": "COMPLETE",
            "precipitation_sum": 2.5 + offset,
            "et0_fao_evapotranspiration": 4.0 + offset * 0.1,
        })
    return {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": 15.5,
        "requested_longitude": 48.2,
        "timezone": "Asia/Aden",
        "start_date": "2026-12-01",
        "end_date": "2026-12-03",
        "recency_status": "PAST_EXPECTED_PUBLICATION_DELAY",
        "units": {
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
        },
        "records": records,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
        "provider_usage_mode": "NON_COMMERCIAL",
        "provider_billing_call_equivalent_estimate": 0.25,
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


def test_soilgrids_raster_metadata_conflict_is_retained_and_depth_is_excluded():
    payload = valid_bundle()
    soil = valid_soilgrids()
    depth = soil["properties"]["wv0033"]["depth_intervals"]["30-60cm"]
    depth["status"] = "QUALITY_CONFLICTED"
    depth["quantiles"]["Q0.05"] = {
        "status": "QUALITY_CONFLICTED",
        "value_m3_m3": None,
        "reason": "GEOTIFF_SCALE_OFFSET_SEMANTICS_UNVERIFIED",
    }
    payload["soilgrids"] = soil

    assessment = assess_farm_evidence(payload)
    result = assessment["evidence"]["soilgrids"]

    assert result["status"] == "PARTIAL"
    assert result["available"] is True
    assert result["usable_depth_count"] == 5
    assert result["quality_conflict_depth_count"] == 1
    assert result["depth_profiles"]["30-60cm"]["available"] is False
    assert result["depth_profiles"]["30-60cm"]["wv0033_status"] == "QUALITY_CONFLICTED"
    capacity = assessment["evidence"]["soil_capacity_reference"]
    # Tomato's 0.6–1.2 m reference root interval intersects 30–60 cm.
    # Since that required layer is conflicted, neither outer bound can be
    # integrated completely; the capacity envelope must remain unavailable.
    assert capacity["status"] == "REFERENCE_ENVELOPE_UNAVAILABLE"
    assert capacity["outer_sensitivity_envelope"]["lower_taw_mm"] is None
    assert capacity["outer_sensitivity_envelope"]["upper_taw_mm"] is None
    assert "30-60cm" in capacity["outer_sensitivity_envelope"]["lower_bound"]["missing_layers"]
    assert "30-60cm" in capacity["outer_sensitivity_envelope"]["upper_bound"]["missing_layers"]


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

def test_historical_weather_assessment_preserves_daily_reanalysis_without_effective_rainfall_promotion():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    payload["historical_weather"] = valid_historical_weather()

    result = assess_farm_evidence(payload)
    history = result["evidence"]["historical_weather"]

    assert result["available_evidence_count"] == 6
    assert history["available"] is True
    assert history["status"] == "AVAILABLE"
    assert history["daily_record_count"] == 3
    assert history["daily_water_balance_usable_record_count"] == 3
    assert history["daily_records"][0]["raw_precipitation_mm_day"] == 2.5
    assert history["daily_records"][0]["et0_reference_mm_day"] == 4.0
    assert history["daily_records"][0]["raw_precipitation_is_effective_rainfall"] is False
    assert history["operational_use_allowed"] is False
    assert result["cross_source_policy"]["historical_reanalysis_used_as_weather_station"] is False
    assert result["cross_source_policy"]["historical_raw_precipitation_used_as_effective_rainfall"] is False


def test_partial_historical_weather_days_remain_partial_and_are_not_filled():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["records"][1]["record_status"] = "PARTIAL"
    history["records"][1]["precipitation_sum"] = None
    payload["historical_weather"] = history

    assessed = assess_farm_evidence(payload)["evidence"]["historical_weather"]

    assert assessed["status"] == "PARTIAL"
    assert assessed["daily_water_balance_usable_record_count"] == 2
    assert assessed["daily_records"][1]["raw_precipitation_mm_day"] is None
    assert assessed["daily_records"][1]["usable_for_daily_water_balance"] is False


def test_historical_weather_timezone_mismatch_is_not_usable():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["timezone"] = "UTC"
    payload["historical_weather"] = history

    assessed = assess_farm_evidence(payload)["evidence"]["historical_weather"]

    assert assessed["status"] == "QUALITY_CONFLICTED"
    assert assessed["available"] is False
    assert assessed["timezone_match"] is False
    assert assessed["daily_water_balance_usable_record_count"] == 0


def test_historical_weather_rejects_date_gaps_duplicate_dates_and_coordinate_mismatch():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["records"][1]["date"] = history["records"][0]["date"]
    payload["historical_weather"] = history

    with pytest.raises(FarmEvidenceAssessmentError, match="unique, ordered and contiguous"):
        assess_farm_evidence(payload)

    history = valid_historical_weather()
    history["requested_longitude"] = 48.3
    payload["historical_weather"] = history
    with pytest.raises(FarmEvidenceAssessmentError, match="do not match"):
        assess_farm_evidence(payload)


def test_historical_weather_cannot_be_promoted_to_effective_rainfall_or_field_measurement():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["raw_precipitation_is_effective_rainfall"] = True
    payload["historical_weather"] = history

    with pytest.raises(FarmEvidenceAssessmentError, match="cannot be relabelled"):
        assess_farm_evidence(payload)

    history["raw_precipitation_is_effective_rainfall"] = False
    history["evidence_class"] = "MEASURED"
    payload["historical_weather"] = history
    with pytest.raises(FarmEvidenceAssessmentError, match="MODEL_ESTIMATE"):
        assess_farm_evidence(payload)

def test_historical_weather_rejects_unsupported_units_and_unpublished_recency():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["units"]["precipitation_sum"] = "inches/day"
    payload["historical_weather"] = history

    with pytest.raises(FarmEvidenceAssessmentError, match="must both use mm/day"):
        assess_farm_evidence(payload)

    history = valid_historical_weather()
    history["recency_status"] = "WITHIN_EXPECTED_PUBLICATION_DELAY"
    payload["historical_weather"] = history
    with pytest.raises(FarmEvidenceAssessmentError, match="publication delay"):
        assess_farm_evidence(payload)


def test_historical_weather_cannot_extend_beyond_assessment_date_or_without_farm_coordinates():
    payload = valid_bundle()
    payload["farm"]["latitude"] = 15.5
    payload["farm"]["longitude"] = 48.2
    history = valid_historical_weather()
    history["end_date"] = "2026-12-18"
    payload["historical_weather"] = history

    with pytest.raises(FarmEvidenceAssessmentError, match="after assessment_date"):
        assess_farm_evidence(payload)

    payload = valid_bundle()
    payload["historical_weather"] = valid_historical_weather()
    with pytest.raises(FarmEvidenceAssessmentError, match="Farm coordinates are required"):
        assess_farm_evidence(payload)

def test_farm_assessment_resolves_crop_stage_from_existing_planting_date():
    payload = valid_bundle()
    payload["assessment_date"] = "2026-11-20"
    payload["farm"]["planting_date_iso"] = "2026-10-01"
    payload["sentinel2"]["acquired_at"] = "2026-11-19T10:20:00Z"
    payload["wapor"]["period_end"] = "2026-11-15"

    result = assess_farm_evidence(payload)
    phenology = result["evidence"]["crop_phenology"]

    assert phenology["status"] == "STAGE_RESOLVED"
    assert phenology["resolved_stage_code"] == "DEVELOPMENT"
    assert phenology["days_after_planting"] == 50
    assert phenology["management_scenarios_aggregated"] is True
    assert phenology["kc_reference_range"]["min"] == pytest.approx(0.766667, abs=1e-5)
    assert result["cross_source_policy"]["crop_phenology_reference_used_as_observed_stage"] is False
    assert result["cross_source_policy"]["kc_reference_range_used_as_operational_value"] is False


def test_farm_assessment_keeps_stage_unknown_when_planting_date_is_absent():
    payload = valid_bundle()
    result = assess_farm_evidence(payload)
    phenology = result["evidence"]["crop_phenology"]

    assert phenology["status"] == "PLANTING_DATE_MISSING"
    assert phenology["resolved_stage_code"] is None
    assert phenology["kc_reference_range"] is not None
    assert phenology["operational_use_allowed"] is False


def test_farm_assessment_builds_provisional_stage_climate_context_from_era5_records():
    from datetime import date, timedelta

    payload = valid_bundle()
    payload["assessment_date"] = "2026-04-30"
    payload["sentinel2"]["acquired_at"] = "2026-04-29T10:20:00Z"
    payload["wapor"]["period_end"] = "2026-04-15"
    payload["farm"].update({
        "latitude": 15.5,
        "longitude": 48.2,
        "planting_date_iso": "2026-01-01",
    })
    payload["weather"]["valid_date"] = "2026-04-30"
    payload["water_balance"]["state_date"] = "2026-04-30"

    start = date(2026, 3, 12)
    records = []
    for offset in range(45):
        day = start + timedelta(days=offset)
        records.append({
            "date": day.isoformat(),
            "record_status": "COMPLETE",
            "precipitation_sum": 2.0,
            "et0_fao_evapotranspiration": 4.0,
            "relative_humidity_2m_min": 30.0,
            "wind_speed_10m_mean": 2.0,
        })
    payload["historical_weather"] = {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": 15.5,
        "requested_longitude": 48.2,
        "timezone": "Asia/Aden",
        "start_date": "2026-03-12",
        "end_date": "2026-04-25",
        "recency_status": "PAST_EXPECTED_PUBLICATION_DELAY",
        "units": {
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
            "relative_humidity_2m_min": "%",
            "wind_speed_10m_mean": "m/s",
        },
        "records": records,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }

    result = assess_farm_evidence(payload)
    stage = result["evidence"]["stage_climate_context"]

    assert result["evidence"]["crop_phenology"]["resolved_stage_code"] == "LATE_SEASON"
    assert stage["current_stage"]["status"] == "PROVISIONAL_STAGE_TO_DATE"
    assert stage["mid_season"]["status"] == "COMPLETE_STAGE_PERIOD"
    assert stage["mid_season"]["stage_code"] == "MID_SEASON"
    assert stage["mid_season"]["stage_mean_inputs"]["valid_day_count"] == 40
    assert stage["mid_season"]["stage_mean_inputs"]["relative_humidity_2m_min_stage_mean_percent"] == 30.0
    assert stage["late_season"]["status"] == "PROVISIONAL_STAGE_TO_DATE"
    assert stage["late_season"]["provisional_stage_to_date_means"]["valid_day_count"] == 5
    assert stage["late_season"]["stage_mean_inputs"] is None
    assert stage["operational_use_allowed"] is False

    adjusted = result["evidence"]["climate_adjusted_crop_coefficients"]
    assert adjusted["status"] == "PARTIALLY_ADJUSTED"
    assert adjusted["mid_season_status"] == "ADJUSTED"
    assert adjusted["late_season_status"] == "LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY"
    assert adjusted["adjustment"]["kc_mid_adjusted_range"] is not None
    assert adjusted["adjustment"]["kc_end_adjusted_range"] is None
    assert adjusted["operational_use_allowed"] is False
    assert result["cross_source_policy"]["provisional_stage_climate_used_for_kc_adjustment"] is False
    assert result["cross_source_policy"]["climate_adjusted_kc_used_as_operational_value"] is False


def test_sentinel_scene_acquired_after_assessment_date_is_rejected_in_farm_timezone():
    payload = valid_bundle()
    payload["sentinel2"]["acquired_at"] = "2026-12-18T00:30:00Z"

    with pytest.raises(FarmEvidenceAssessmentError, match="Sentinel-2 acquisition date"):
        assess_farm_evidence(payload)


def test_wapor_period_ending_after_assessment_date_is_rejected():
    payload = valid_bundle()
    payload["wapor"]["period_end"] = "2026-12-18"

    with pytest.raises(FarmEvidenceAssessmentError, match="WaPOR period_end"):
        assess_farm_evidence(payload)


def test_satellite_evidence_ending_on_assessment_date_remains_eligible():
    payload = valid_bundle()
    payload["sentinel2"]["acquired_at"] = "2026-12-17T20:59:59Z"
    payload["wapor"]["period_end"] = "2026-12-17"

    result = assess_farm_evidence(payload)

    assert result["evidence"]["sentinel2"]["available"] is True
    assert result["evidence"]["wapor"]["available"] is True


def test_soilgrids_partial_spatial_support_is_preserved_and_never_promoted():
    payload = valid_bundle()
    soil = valid_soilgrids()
    for depth in (
        "0-5cm", "5-15cm", "15-30cm",
        "30-60cm", "60-100cm", "100-200cm",
    ):
        for property_code in ("wv0033", "wv1500"):
            depth_data = soil["properties"][property_code]["depth_intervals"][depth]
            depth_data["status"] = "PARTIAL_SPATIAL_SUPPORT"
            for quantile in depth_data["quantiles"].values():
                quantile["status"] = "PARTIAL_SPATIAL_SUPPORT"
                quantile["value_m3_m3"] = None
        soil["hydraulic_consistency_by_depth"][depth]["status"] = "INCOMPLETE"
    payload["soilgrids"] = soil

    result = assess_farm_evidence(payload)
    assessed = result["evidence"]["soilgrids"]

    assert assessed["status"] == "PARTIAL"
    assert assessed["available"] is False
    assert assessed["usable_depth_count"] == 0
    assert assessed["partial_spatial_support_depth_count"] == 6
    assert assessed["root_zone_taw_calculated"] is False
    assert assessed["operational_use_allowed"] is False



def test_assess_farm_evidence_exposes_wapor_aeti_and_gbwp_without_operational_promotion():
    bundle = valid_bundle()
    bundle["wapor_aeti"] = {
        "source_id": "fao_wapor_v3_l2", "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "period_start": "2026-12-01", "period_end": "2026-12-10",
        "unit": "mm/day", "mean_mm_day": 2.0, "median_mm_day": 1.8,
        "period_days": 10, "period_depth_mm": 20.0, "includes_interception": True,
        "valid_pixel_count": 8, "valid_pixel_fraction": 0.8,
        "geometry_coverage_fraction": 0.95, "spatial_resolution_m": 100,
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
    }
    bundle["wapor_gbwp"] = {
        "source_id": "fao_wapor_v3_l2", "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "period_start": "2026-01-01", "period_end": "2026-06-30",
        "period_code": "2026-S1", "unit": "kg/m3", "mean_kg_m3": 1.2,
        "median_kg_m3": 1.1, "valid_pixel_count": 8, "valid_pixel_fraction": 0.8,
        "geometry_coverage_fraction": 0.95, "spatial_resolution_m": 100,
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
    }
    result = assess_farm_evidence(bundle)
    assert result["evidence"]["wapor_aeti"]["available"] is True
    assert result["evidence"]["wapor_aeti"]["period_depth_mm"] == 20.0
    assert result["evidence"]["wapor_gbwp"]["available"] is True
    assert result["cross_source_policy"]["wapor_aeti_used_as_crop_transpiration_or_irrigation_requirement"] is False
    assert result["cross_source_policy"]["wapor_gbwp_used_as_marketable_yield_or_economic_return"] is False
