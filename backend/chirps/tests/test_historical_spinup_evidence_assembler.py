from datetime import date, timedelta

from historical_spinup_evidence_assembler import (
    assemble_historical_root_zone_spinup,
)


PLANTING = date(2026, 1, 1)
ASSESSMENT = date(2026, 3, 2)
HISTORICAL_END = ASSESSMENT - timedelta(days=5)
DEPTHS = (
    "0-5cm", "5-15cm", "15-30cm",
    "30-60cm", "60-100cm", "100-200cm",
)


def soilgrids(*, missing_depths=(), quality_conflict_depths=()):
    profiles = {}
    for depth in DEPTHS:
        conflicted = depth in quality_conflict_depths
        available = depth not in missing_depths and not conflicted
        profiles[depth] = {
            "available": available,
            "wv0033_status": "QUALITY_CONFLICTED" if conflicted else ("AVAILABLE" if available else "UNAVAILABLE"),
            "wv1500_status": "AVAILABLE" if available else ("QUALITY_CONFLICTED" if conflicted else "UNAVAILABLE"),
            "field_capacity_reference_33kPa_m3_m3": {
                "Q0.05": 0.30, "Q0.5": 0.35, "Q0.95": 0.40,
            } if available else {},
            "wilting_point_reference_1500kPa_m3_m3": {
                "Q0.05": 0.10, "Q0.5": 0.15, "Q0.95": 0.20,
            } if available else {},
        }
    return {
        "available": True,
        "status": "AVAILABLE",
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "evidence_class": "MODEL_ESTIMATE",
        "operational_use_allowed": False,
        "depth_profiles": profiles,
    }


def make_inputs(*, missing_weather_date=None, soil=None, start_date=PLANTING):
    day_count = (HISTORICAL_END - start_date).days + 1
    records = []
    for index in range(day_count):
        day = start_date + timedelta(days=index)
        records.append({
            "date": day.isoformat(),
            "record_status": "COMPLETE",
            "raw_precipitation_mm_day": 1.0,
            "et0_reference_mm_day": 3.0,
            "usable_for_daily_water_balance": True,
        })
    if missing_weather_date:
        for record in records:
            if record["date"] == missing_weather_date:
                record["usable_for_daily_water_balance"] = False
                record["et0_reference_mm_day"] = None

    collection = {
        "farm_id": "farm-1",
        "crop_code": "TOMATO",
        "assessment_date": ASSESSMENT.isoformat(),
        "farm_context": {
            "timezone": "Asia/Aden",
            "planting_date_iso": PLANTING.isoformat(),
        },
    }
    assessment = {
        "evidence": {
            "historical_weather": {
                "available": True,
                "status": "AVAILABLE",
                "source_id": "open_meteo_era5_seamless_reanalysis",
                "evidence_class": "MODEL_ESTIMATE",
                "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
                "timezone_match": True,
                "coordinates_match": True,
                "raw_precipitation_is_effective_rainfall": False,
                "operational_use_allowed": False,
                "publication_delay_days": 5,
                "date_window": {
                    "start_date": start_date.isoformat(),
                    "end_date": HISTORICAL_END.isoformat(),
                    "day_count": day_count,
                },
                "daily_records": records,
            },
            "soilgrids": soil or soilgrids(),
        }
    }
    farm = {"farm_id": "farm-1", "crop_code": "TOMATO"}
    return collection, assessment, farm


def test_assembles_and_replays_complete_historical_window_but_not_current_days():
    collection, assessment, farm = make_inputs()

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT"
    assert result["replay"]["status"] == "HISTORICAL_BOUNDED_REPLAY_COMPLETE"
    assert result["replay"]["day_count"] == (HISTORICAL_END - PLANTING).days + 1
    assert result["historical_end_date"] == HISTORICAL_END.isoformat()
    assert result["uncovered_recent_dates"] == [
        (HISTORICAL_END + timedelta(days=offset)).isoformat()
        for offset in range(1, 6)
    ]
    assert result["current_state_available"] is False
    assert result["initial_state_known"] is False
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_instruction"] is None


def test_missing_historical_weather_day_defers_replay_without_filling_gap():
    missing = (PLANTING + timedelta(days=12)).isoformat()
    collection, assessment, farm = make_inputs(missing_weather_date=missing)

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "HISTORICAL_WEATHER_HAS_GAPS_OR_MISSING_WATER_VARIABLES"
    assert result["details"]["missing_dates"] == [missing]


def test_window_clamped_after_planting_does_not_claim_full_crop_cycle_replay():
    collection, assessment, farm = make_inputs(
        start_date=PLANTING + timedelta(days=1)
    )

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "HISTORICAL_WINDOW_DOES_NOT_REACH_PLANTING_DATE"


def test_missing_required_soil_layer_defers_instead_of_extrapolating():
    collection, assessment, farm = make_inputs(
        soil=soilgrids(missing_depths={"60-100cm"})
    )

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "STAGE_SPECIFIC_SOIL_CAPACITY_UNAVAILABLE"


def test_maize_reference_is_deferred_when_root_depth_exceeds_two_meter_profile():
    collection, assessment, farm = make_inputs()
    collection["crop_code"] = "MAIZE_GRAIN"

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "CROP_STAGE_OR_ROOT_DEPTH_REFERENCE_UNAVAILABLE"


def test_missing_planting_date_defers_without_requesting_farmer_inputs():
    collection, assessment, farm = make_inputs()
    collection["farm_context"]["planting_date_iso"] = None

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "PLANTING_DATE_UNAVAILABLE"


def test_logged_irrigation_event_is_retained_but_not_misrepresented_as_net_or_complete():
    collection, assessment, farm = make_inputs()
    event_date = PLANTING + timedelta(days=10)
    operations = [{
        "farm_id": "farm-1",
        "plot_id": None,
        "type": "IRRIGATION",
        "operation_id": "irrigation-event-10",
        "occurred_at": f"{event_date.isoformat()}T09:00:00+03:00",
        "water_depth_mm": 12.0,
        "quantity_basis": "MEASURED",
    }]

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
        operations=operations,
    )

    assert result["status"] == "HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT"
    assert result["irrigation_event_count_retained"] == 1
    day = next(item for item in result["replay"]["daily"] if item["date"] == event_date.isoformat())
    assert day["net_irrigation_bound_mm"]["minimum"] == 0.0
    assert "irrigation-event-10" in day["net_irrigation_bound_mm"]["source_ids"]
    assert "PARTIAL_OPERATION_LOG_NOT_PROVEN_COMPLETE" in day["net_irrigation_bound_mm"]["quantity_bases"]
    assert result["irrigation_log_completeness_verified"] is False



def test_quality_conflicted_soil_layer_is_preserved_in_historical_spinup_deferral():
    collection, assessment, farm = make_inputs(
        soil=soilgrids(quality_conflict_depths={"30-60cm"})
    )

    result = assemble_historical_root_zone_spinup(
        collection=collection,
        assessment=assessment,
        farm=farm,
    )

    assert result["status"] == "DEFERRED"
    assert result["reason"] == "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_ROOT_DEPTH"
    assert result["details"]["dates"]
    assert all(
        item["quality_conflict_layers"] == ["30-60cm"]
        for item in result["details"]["dates"]
    )
    assert result["operational_recommendation_allowed"] is False
    assert result["irrigation_instruction"] is None
