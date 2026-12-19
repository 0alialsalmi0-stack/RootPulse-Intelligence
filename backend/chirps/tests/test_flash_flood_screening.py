import pytest

from flash_flood_screening import FlashFloodScreeningError, assess_flash_flood_screen


SOURCE = {
    "source_id": "gpm_imerg_final_half_hourly_v07",
    "product_id": "GPM_3IMERGHH",
    "evidence_class": "REMOTE_SENSING_ESTIMATE",
    "spatial_support": "CATCHMENT_AREAL_MEAN",
    "catchment_id": "WADI_TEST_01",
    "run_type": "FINAL",
}
CATCHMENT = {"catchment_id": "WADI_TEST_01", "area_km2": 12.5,
             "region_code": "YE-HU", "season_code": "KHARIF_2026"}


def records(amounts):
    result = []
    start = "2026-09-01T00:00:00Z"
    from datetime import datetime, timedelta, timezone
    current = datetime.fromisoformat(start.replace("Z", "+00:00"))
    for amount in amounts:
        end = current + timedelta(minutes=30)
        result.append({
            "interval_start_utc": current.isoformat(),
            "interval_end_utc": end.isoformat(),
            "precipitation_mm_30min": amount,
            "valid_area_fraction": 1.0,
            "spatial_support": "CATCHMENT_AREAL_MEAN",
            "catchment_id": "WADI_TEST_01",
            "source_id": "gpm_imerg_final_half_hourly_v07",
            "product_id": "GPM_3IMERGHH",
            "run_type": "FINAL",
        })
        current = end
    return result


def test_rainfall_metrics_are_computed_without_inventing_flood_probability():
    result = assess_flash_flood_screen(
        records([2.0, 3.0, 1.0, 0.5, 0.0, 1.0]),
        rainfall_source=SOURCE,
        catchment=CATCHMENT,
    )
    assert result["status"] == "NOT_ASSESSED_NO_LOCAL_TRIGGER_RULE"
    assert result["rainfall_metrics"]["period_total_mm"] == 7.5
    assert result["rainfall_metrics"]["maximum_30min_intensity_mm_h"] == 6.0
    assert result["rainfall_metrics"]["maximum_1h_total_mm"] == 5.0
    assert result["rainfall_metrics"]["maximum_3h_total_mm"] == 7.5
    assert result["flood_probability"] is None
    assert result["discharge_m3_s"] is None
    assert result["operational_warning"] is False


def test_local_cited_rule_can_trigger_only_a_rainfall_screen():
    result = assess_flash_flood_screen(
        records([4.0, 4.0]),
        rainfall_source=SOURCE,
        catchment=CATCHMENT,
        trigger_rule={
            "rule_id": "WADI_TEST_30MIN_RULE",
            "source_id": "local_hydrology_bulletin",
            "citation": "Local authority bulletin, hypothetical fixture reference",
            "region_code": "YE-HU",
            "season_code": "KHARIF_2026",
            "catchment_scope": ["WADI_TEST_01"],
            "variable": "maximum_30min_intensity_mm_h",
            "threshold": 7.0,
        },
    )
    assert result["status"] == "SOURCE_BACKED_RAINFALL_TRIGGER_SCREEN"
    assert result["trigger"]["exceeded"] is True
    assert result["trigger"]["interpretation"] == "RAIN_FALL_TRIGGER_SCREEN_NOT_FLOOD_PREDICTION"
    assert result["flood_probability"] is None


def test_rule_scope_mismatch_is_not_assessed():
    result = assess_flash_flood_screen(
        records([1.0]),
        rainfall_source=SOURCE,
        catchment=CATCHMENT,
        trigger_rule={
            "rule_id": "OTHER_BASIN",
            "source_id": "local_hydrology_bulletin",
            "citation": "Published reference",
            "region_code": "YE-HU",
            "season_code": "KHARIF_2026",
            "catchment_scope": ["OTHER_WADI"],
            "variable": "period_total_mm",
            "threshold": 1.0,
        },
    )
    assert result["status"] == "NOT_ASSESSED_RULE_SCOPE_MISMATCH"


def test_rejects_gaps_and_non_half_hour_records():
    items = records([1.0, 1.0])
    items[1]["interval_start_utc"] = "2026-09-01T01:00:00+00:00"
    items[1]["interval_end_utc"] = "2026-09-01T01:30:00+00:00"
    with pytest.raises(FlashFloodScreeningError, match="contiguous"):
        assess_flash_flood_screen(items, rainfall_source=SOURCE, catchment=CATCHMENT)


def test_rejects_missing_product_lineage():
    source = dict(SOURCE)
    source.pop("product_id")
    with pytest.raises(FlashFloodScreeningError):
        assess_flash_flood_screen(records([1.0]), rainfall_source=source, catchment=CATCHMENT)



def test_partial_areal_coverage_suppresses_trigger_assessment():
    items = records([5.0, 5.0])
    items[1]["valid_area_fraction"] = 0.75
    result = assess_flash_flood_screen(
        items,
        rainfall_source=SOURCE,
        catchment=CATCHMENT,
        trigger_rule={
            "rule_id": "WADI_TEST_30MIN_RULE",
            "source_id": "local_hydrology_bulletin",
            "citation": "Local authority bulletin, hypothetical fixture reference",
            "region_code": "YE-HU",
            "season_code": "KHARIF_2026",
            "catchment_scope": ["WADI_TEST_01"],
            "variable": "maximum_30min_intensity_mm_h",
            "threshold": 7.0,
        },
    )
    assert result["status"] == "NOT_ASSESSED_INSUFFICIENT_AREAL_COVERAGE"
    assert result["trigger"] is None



def test_rejects_mixing_imerg_early_late_and_final_runs():
    items = records([2.0, 3.0])
    items[1]["run_type"] = "LATE"
    with pytest.raises(FlashFloodScreeningError, match="run type"):
        assess_flash_flood_screen(items, rainfall_source=SOURCE, catchment=CATCHMENT)
