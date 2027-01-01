from datetime import date, timedelta

from irrigation_event_intelligence import build_irrigation_event_intelligence


def _radar(day, vv, vh, item_id):
    return {
        "date": day,
        "acquired_at": f"{day}T06:00:00Z",
        "item_id": item_id,
        "gamma0_vv_db_median": vv,
        "gamma0_vh_db_median": vh,
        "valid_pixel_count": 80,
        "valid_pixel_fraction": 0.8,
    }


def _optical(day, ndmi, item_id):
    return {
        "date": day,
        "acquired_at": f"{day}T07:00:00Z",
        "item_id": item_id,
        "ndmi": ndmi,
        "valid_pixel_count": 80,
        "valid_pixel_fraction": 0.8,
    }


def _daily(start, days, *, rainfall_day=None, rainfall_value=0.0, et0=5.0):
    rainfall = []
    et0_rows = []
    for offset in range(1, days + 1):
        day = (date.fromisoformat(start) + timedelta(days=offset)).isoformat()
        rainfall.append({
            "date": day,
            "value": rainfall_value if day == rainfall_day else 0.0,
            "unit": "mm/day",
        })
        et0_rows.append({"date": day, "value": et0, "unit": "mm/day"})
    return rainfall, et0_rows


def _base_inputs():
    start = "2026-10-01"
    end = "2026-10-11"
    radar = [
        _radar(start, -15.0, -22.0, "S1-A"),
        _radar(end, -13.5, -20.5, "S1-B"),
    ]
    optical = [
        _optical(start, 0.20, "S2-A"),
        _optical(end, 0.31, "S2-B"),
    ]
    rainfall, et0 = _daily(start, 10)
    return radar, optical, rainfall, et0


def test_coincident_radar_optical_change_and_complete_zero_rainfall_is_only_an_unconfirmed_screen():
    radar, optical, rainfall, et0 = _base_inputs()

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
    )

    assert result["status"] == "POTENTIAL_RESPONSE_SCREEN_AVAILABLE"
    window = result["event_windows"][0]
    assert window["status"] == "POTENTIAL_IRRIGATION_RESPONSE_SCREEN"
    assert window["event_class"] == "POTENTIAL_IRRIGATION_RESPONSE_UNCONFIRMED"
    assert window["confirmed_irrigation_event"] is False
    assert window["probability"] is None
    assert window["surface_change"]["sentinel1_delta_gamma0_vv_db"] == 1.5
    assert window["surface_change"]["sentinel1_delta_gamma0_vh_db"] == 1.5
    assert window["surface_change"]["sentinel2_delta_ndmi"] == 0.11
    assert window["rainfall_context"]["coverage_complete"] is True
    assert window["rainfall_context"]["raw_precipitation_total_mm"] == 0.0
    assert window["evaporative_demand_context"]["reference_et0_total_mm"] == 50.0
    assert window["time_window_is_an_interval_not_an_event_timestamp"] is True
    assert result["remote_sensing_event_is_confirmed"] is False
    assert result["operational_recommendation_allowed"] is False


def test_positive_rainfall_is_an_alternative_not_automatically_classified_as_irrigation():
    radar, optical, rainfall, et0 = _base_inputs()
    rainfall[3]["value"] = 4.0

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
    )

    window = result["event_windows"][0]
    assert window["status"] == "ALTERNATIVE_RAINFALL_PRESENT"
    assert window["event_class"] == "UNRESOLVED_RAINFALL_OR_IRRIGATION"
    assert window["confirmed_irrigation_event"] is False


def test_incomplete_rainfall_coverage_is_unknown_not_zero():
    radar, optical, rainfall, et0 = _base_inputs()
    rainfall.pop(4)

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
    )

    window = result["event_windows"][0]
    assert window["status"] == "NOT_ASSESSED"
    assert window["reason"] == "DAILY_RAINFALL_COVERAGE_INCOMPLETE"
    assert window["rainfall_context"]["raw_precipitation_total_mm"] is None


def test_recorded_irrigation_and_rainfall_operations_are_separate_from_remote_detection():
    radar, optical, rainfall, et0 = _base_inputs()
    operations = [
        {
            "plot_id": "plot-1",
            "type": "IRRIGATION",
            "occurred_at": "2026-10-06T09:00:00+03:00",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 12.0,
        },
        {
            "plot_id": "plot-1",
            "type": "OBSERVED_RAINFALL",
            "occurred_at": "2026-10-07T10:00:00+03:00",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 2.0,
        },
        {
            "plot_id": "other-plot",
            "type": "IRRIGATION",
            "occurred_at": "2026-10-08T10:00:00+03:00",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 20.0,
        },
    ]

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
        operations=operations,
    )

    window = result["event_windows"][0]
    assert len(result["recorded_irrigation_operations"]) == 1
    assert len(result["recorded_rainfall_operations"]) == 1
    assert window["recorded_irrigation_operation_in_window"] is True
    assert window["status"] == "ALTERNATIVE_RAINFALL_PRESENT"
    assert window["rainfall_context"]["recorded_farm_rainfall_mm"] == 2.0
    assert result["recorded_operations_are_not_remote_detections"] is True
    assert result["remote_sensing_event_is_confirmed"] is False
    assert "OBSERVED" in result["evidence_classes"]


def test_missing_radar_or_insufficient_history_returns_not_assessed():
    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=[],
        sentinel2_observations=[_optical("2026-10-01", 0.2, "S2-A")],
        historical_precipitation=[],
        historical_et0=[],
    )

    assert result["status"] == "NOT_ASSESSED"
    assert result["reason"] == "INSUFFICIENT_SENTINEL1_OR_SENTINEL2_TEMPORAL_OBSERVATIONS"
    assert result["event_windows"] == []
    assert result["probability"] is None

def test_best_supported_scene_per_date_is_selected_for_radar_and_optical_pairing():
    radar, optical, rainfall, et0 = _base_inputs()
    radar.extend([
        _radar("2026-10-01", -14.0, -21.0, "S1-A-LOWER-SUPPORT"),
    ])
    radar[-1]["valid_pixel_count"] = 120
    radar[-1]["valid_pixel_fraction"] = 0.95
    optical.extend([
        _optical("2026-10-01", 0.25, "S2-A-LOWER-SUPPORT"),
    ])
    optical[-1]["valid_pixel_count"] = 120
    optical[-1]["valid_pixel_fraction"] = 0.95

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
    )

    window = result["event_windows"][0]
    assert window["surface_change"]["radar_before_item_id"] == "S1-A-LOWER-SUPPORT"
    assert window["surface_change"]["optical_before_item_id"] == "S2-A-LOWER-SUPPORT"
    assert window["surface_change"]["sentinel1_delta_gamma0_vv_db"] == 0.5
    assert window["surface_change"]["sentinel2_delta_ndmi"] == 0.06


def test_conflicting_daily_rainfall_duplicates_are_unknown_not_last_write_wins():
    radar, optical, rainfall, et0 = _base_inputs()
    rainfall.append({
        "date": "2026-10-05",
        "value": 7.0,
        "unit": "mm/day",
    })

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
    )

    window = result["event_windows"][0]
    assert window["status"] == "NOT_ASSESSED"
    assert window["reason"] == "DAILY_RAINFALL_COVERAGE_INCOMPLETE"
    assert window["rainfall_context"]["coverage_complete"] is False
    assert window["rainfall_context"]["raw_precipitation_total_mm"] is None


def test_recorded_rainfall_events_are_summed_across_the_window():
    radar, optical, rainfall, et0 = _base_inputs()
    operations = [
        {
            "plot_id": "plot-1",
            "type": "OBSERVED_RAINFALL",
            "occurred_at": "2026-10-04T08:00:00Z",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 2.0,
        },
        {
            "plot_id": "plot-1",
            "type": "OBSERVED_RAINFALL",
            "occurred_at": "2026-10-08T08:00:00Z",
            "quantity_basis": "MEASURED",
            "water_depth_mm": 3.0,
        },
    ]

    result = build_irrigation_event_intelligence(
        plot_id="plot-1",
        sentinel1_observations=radar,
        sentinel2_observations=optical,
        historical_precipitation=rainfall,
        historical_et0=et0,
        operations=operations,
    )

    window = result["event_windows"][0]
    assert window["status"] == "ALTERNATIVE_RAINFALL_PRESENT"
    assert window["rainfall_context"]["recorded_farm_rainfall_mm"] == 5.0

