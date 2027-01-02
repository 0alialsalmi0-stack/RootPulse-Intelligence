import json
from datetime import date
from pathlib import Path

import pytest
import requests
from shapely.geometry import Point, shape

import requests

import hadramout_spatial_acceptance as acceptance

from historical_weather import HistoricalWeatherError

from hadramout_spatial_acceptance import (
    AOI_PATH,
    REQUIRED_AOI_IDS,
    _safe_failure,
    compare_wapor_acceptance,
    classify_sentinel_spatial_support,
    fetch_open_meteo_with_bounded_retries,
    load_validation_aois,
    summarize_soilgrids_acceptance,
    summarize_chirps_point_context,
)
from soilgrids_wcs import DEPTH_INTERVALS, PREDICTION_QUANTILES


def _complete_soilgrids_payload():
    properties = {}
    hydraulic = {}
    for property_code in ("wv0033", "wv1500"):
        depth_results = {}
        for depth in DEPTH_INTERVALS:
            if property_code == "wv0033":
                values = {"Q0.05": 0.20, "Q0.5": 0.25, "Q0.95": 0.30}
            else:
                values = {"Q0.05": 0.10, "Q0.5": 0.15, "Q0.95": 0.20}
            depth_results[depth] = {
                "status": "AVAILABLE",
                "quantiles": {
                    quantile: {
                        "status": "AVAILABLE",
                        "value_m3_m3": values[quantile],
                        "pixel_count": 8,
                        "valid_pixel_count": 8,
                    }
                    for quantile in PREDICTION_QUANTILES
                },
            }
        properties[property_code] = {"depth_intervals": depth_results}
    for depth in DEPTH_INTERVALS:
        hydraulic[depth] = {
            "status": "CONSISTENT_WV0033_ABOVE_WV1500",
            "wv0033_q50_m3_m3": 0.25,
            "wv1500_q50_m3_m3": 0.15,
        }
    return {
        "expected_coverage_count": 36,
        "properties": properties,
        "hydraulic_consistency_by_depth": hydraulic,
        "spatial_resolution": "read from GeoTIFF",
        "geometry_type": "Polygon",
        "temporal_support": "Static modelled soil-property maps",
    }


def _wapor_result():
    return {
        "statistics": {"mean": 42.0, "median": 41.0, "minimum": 32.0, "maximum": 51.0},
        "valid_pixel_count": 9,
        "pixels_inside_polygon": 9,
        "valid_pixel_fraction": 1.0,
        "geometry_coverage_fraction": 1.0,
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        "unit": "%",
        "scale_factor": 0.001,
        "scale_offset": 0.0,
        "mapset_code": "L1-RSM-D",
        "raster_code": "WAPOR-3.L1-RSM-D.2026-12-D1",
        "crs": "EPSG:4326",
        "pixel_size_in_crs_units": [0.0025, 0.0025],
        "temporal_support": {"start_date": "2026-12-01", "end_date": "2026-12-10"},
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "not_field_measurement": True,
        "not_direct_root_zone_measurement": True,
    }


def _independent_wapor_result():
    return {
        "statistics": {"mean": 42.0, "median": 41.0, "minimum": 32.0, "maximum": 51.0},
        "valid_pixel_count": 9,
        "pixels_inside_polygon": 9,
        "valid_pixel_fraction": 1.0,
        "geometry_coverage_fraction": 1.0,
        "unit": "%",
        "scale_factor": 0.001,
        "scale_offset": 0.0,
    }


def test_hadramout_aoi_fixture_covers_coast_wadi_and_plateau():
    aois = load_validation_aois()
    assert {item["aoi_id"] for item in aois} == REQUIRED_AOI_IDS
    assert {item["zone"] for item in aois} == {
        "coastal_plain", "wadi_valley", "plateau"
    }
    assert {item["plot_size_class"] for item in aois} == {"small", "medium", "large"}
    assert all(item["approximate_width_km"] > 0 for item in aois)
    assert all(item["bbox_width_km"] > 0 for item in aois)
    assert all(item["bbox_height_km"] > 0 for item in aois)
    for item in aois:
        polygon = shape(item["geometry"])
        assert polygon.is_valid and not polygon.is_empty
        assert polygon.covers(
            Point(item["center_longitude"], item["center_latitude"])
        )
        assert item["reference_source"].startswith("https://")


def test_aoi_loader_rejects_duplicate_or_missing_validation_zones(tmp_path):
    payload = json.loads(AOI_PATH.read_text(encoding="utf-8"))
    payload["features"][1]["properties"]["aoi_id"] = "coast_mukalla"
    path = tmp_path / "duplicate.geojson"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_validation_aois(path)

    payload = json.loads(AOI_PATH.read_text(encoding="utf-8"))
    payload["features"] = payload["features"][:2]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly the coast, wadi, and plateau"):
        load_validation_aois(path)


def test_soilgrids_acceptance_requires_all_36_layers_and_hydraulic_consistency():
    result = summarize_soilgrids_acceptance(_complete_soilgrids_payload())
    assert result["status"] == "PASSED"
    assert result["expected_layer_count"] == 36
    assert result["enumerated_layer_count"] == 36
    assert result["available_layer_count"] == 36
    assert result["operational_recommendation_allowed"] is False
    assert result["not_field_measurement"] is True


def test_soilgrids_partial_layer_is_not_promoted_to_accepted():
    payload = _complete_soilgrids_payload()
    layer = payload["properties"]["wv0033"]["depth_intervals"]["0-5cm"]["quantiles"]["Q0.05"]
    layer["status"] = "PARTIAL_SPATIAL_SUPPORT"
    layer["value_m3_m3"] = None
    result = summarize_soilgrids_acceptance(payload)
    assert result["status"] == "INCOMPLETE"
    assert result["available_layer_count"] == 35
    assert "wv0033_0-5cm_Q0.05" in result["missing_or_nonavailable_layers"]


def test_soilgrids_hydraulic_inconsistency_is_not_repaired_or_accepted():
    payload = _complete_soilgrids_payload()
    payload["hydraulic_consistency_by_depth"]["30-60cm"] = {
        "status": "PHYSICALLY_INCONSISTENT",
        "wv0033_q50_m3_m3": 0.10,
        "wv1500_q50_m3_m3": 0.20,
    }
    result = summarize_soilgrids_acceptance(payload)
    assert result["status"] == "INCOMPLETE"
    assert result["hydraulically_inconsistent_depths"] == ["30-60cm"]


def test_soilgrids_rejects_incomplete_coverage_contract():
    payload = _complete_soilgrids_payload()
    payload["expected_coverage_count"] = 35
    with pytest.raises(ValueError, match="every depth/quantile"):
        summarize_soilgrids_acceptance(payload)


def test_wapor_client_matches_independent_rasterio_and_has_spatial_support():
    result = compare_wapor_acceptance(_wapor_result(), _independent_wapor_result())
    assert result["status"] == "PASSED"
    assert all(item["matches"] for item in result["statistics"].values())
    assert result["pixel_counts_match"] is True
    assert result["geometry_coverage_matches"] is True


def test_wapor_client_is_not_accepted_when_independent_pixels_or_statistics_differ():
    independent = _independent_wapor_result()
    independent["valid_pixel_count"] = 8
    independent["statistics"]["mean"] = 43.0
    result = compare_wapor_acceptance(_wapor_result(), independent)
    assert result["status"] == "INCOMPLETE"
    assert result["pixel_counts_match"] is False
    assert result["statistics"]["mean"]["matches"] is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("valid_pixel_count", 4),
        ("valid_pixel_fraction", 0.49),
        ("geometry_coverage_fraction", 0.94),
    ],
)
def test_wapor_spatial_support_below_threshold_is_not_accepted(field, value):
    client = _wapor_result()
    client[field] = value
    independent = _independent_wapor_result()
    independent[field] = value
    result = compare_wapor_acceptance(client, independent)
    assert result["status"] == "INCOMPLETE"



def test_aoi_loader_rejects_repeated_plot_size_class(tmp_path):
    payload = json.loads(AOI_PATH.read_text(encoding="utf-8"))
    payload["features"][1]["properties"]["plot_size_class"] = "small"
    path = tmp_path / "repeated-size.geojson"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="small, medium, and large"):
        load_validation_aois(path)



def test_provider_failure_report_never_persists_exception_text(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_SECRET", "test-secret-value")
    failure = _safe_failure(
        RuntimeError(
            "request failed https://provider.example/process?token=test-secret-value "
            "Authorization: Bearer private-bearer-value response_body=private-provider-payload"
        )
    )
    assert failure["status"] == "UNAVAILABLE"
    assert failure["error_type"] == "RuntimeError"
    assert "test-secret-value" not in failure["detail"]
    assert "private-bearer-value" not in failure["detail"]
    assert "private-provider-payload" not in failure["detail"]
    assert "https://" not in failure["detail"]
    assert "[REDACTED]" not in failure["detail"]
    assert failure["detail"] == (
        "Provider failure details omitted for sensitive-data safety."
    )



def test_aoi_loader_rejects_size_metadata_that_disagrees_with_geometry(tmp_path):
    payload = json.loads(AOI_PATH.read_text(encoding="utf-8"))
    payload["features"][0]["properties"]["approximate_width_km"] = 25.0
    path = tmp_path / "incorrect-size.geojson"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match its WGS84 geometry"):
        load_validation_aois(path)



def test_chirps_point_sample_is_explicitly_coarse_context_not_parcel_mean():
    payload = {
        "dataset_version": "3.0",
        "product": "rnl",
        "daily_disaggregation_source": "ECMWF ERA5 reanalysis",
        "spatial_resolution": [0.05, 0.05],
        "records": [
            {"date": "2025-11-01", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-02", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-03", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
        ],
    }
    result = summarize_chirps_point_context(
        payload, 14.540433,
        start_date=date(2025, 11, 1),
        end_date=date(2025, 11, 3),
    )
    assert result["status"] == "COARSE_CONTEXT_ONLY"
    assert result["parcel_average_supported"] is False
    assert result["spatial_support_class"] == "COARSE_GRID_CONTEXT_NOT_PARCEL_STATISTIC"
    assert result["approximate_grid_cell_width_km_at_aoi_latitude"] > 5.0
    assert result["raw_precipitation_is_effective_rainfall"] is False


def test_chirps_context_rejects_missing_daily_pixel():
    payload = {
        "dataset_version": "3.0",
        "product": "rnl",
        "daily_disaggregation_source": "ECMWF ERA5 reanalysis",
        "spatial_resolution": [0.05, 0.05],
        "records": [
            {"date": "2025-11-01", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-02", "valid_pixel_count": 0, "precipitation_mean_mm": 0.0, "precipitation_unit": "mm/day"},
            {"date": "2025-11-03", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
        ],
    }
    result = summarize_chirps_point_context(
        payload, 14.540433,
        start_date=__import__("datetime").date(2025, 11, 1),
        end_date=__import__("datetime").date(2025, 11, 3),
    )
    assert result["status"] == "UNAVAILABLE"



def test_open_meteo_acceptance_retries_transient_read_timeout_then_accepts_fresh():
    from weather_forecast import WeatherForecastError

    calls = []
    delays = []

    def fake_fetcher(latitude, longitude, days):
        calls.append((latitude, longitude, days))
        if len(calls) == 1:
            try:
                raise requests.ReadTimeout("temporary provider read timeout")
            except requests.ReadTimeout as exc:
                raise WeatherForecastError("forecast request failed") from exc
        return {
            "freshness": "FRESH",
            "cache_status": "NETWORK",
            "records": [{"et0_fao_evapotranspiration": 2.0}],
        }

    result, attempts = fetch_open_meteo_with_bounded_retries(
        14.5, 49.1, fetcher=fake_fetcher, sleep=delays.append
    )
    assert attempts == 2
    assert len(calls) == 2
    assert delays == [1.0]
    assert result["freshness"] == "FRESH"
    assert result["acceptance_attempt_count"] == 2


def test_open_meteo_acceptance_never_promotes_stale_cache_to_fresh():
    calls = []
    delays = []

    def stale_fetcher(latitude, longitude, days):
        calls.append((latitude, longitude, days))
        return {
            "freshness": "STALE",
            "cache_status": "STALE_CACHE",
            "records": [],
        }

    result, attempts = fetch_open_meteo_with_bounded_retries(
        14.5, 49.1, fetcher=stale_fetcher, sleep=delays.append
    )
    assert attempts == 3
    assert len(calls) == 3
    assert delays == [1.0, 2.0]
    assert result["freshness"] == "STALE"
    assert result["cache_status"] == "STALE_CACHE"
    assert result["acceptance_attempt_count"] == 3


def test_open_meteo_acceptance_does_not_retry_permanent_http_401():
    from weather_forecast import WeatherForecastError

    calls = []
    response = requests.Response()
    response.status_code = 401
    permanent_error = requests.HTTPError("unauthorized", response=response)

    def unauthorized_fetcher(latitude, longitude, days):
        calls.append((latitude, longitude, days))
        raise WeatherForecastError("forecast unauthorized") from permanent_error

    with pytest.raises(WeatherForecastError):
        fetch_open_meteo_with_bounded_retries(
            14.5, 49.1, fetcher=unauthorized_fetcher, sleep=lambda _: None
        )
    assert len(calls) == 1



def test_sentinel_polygon_support_requires_valid_fraction_not_only_pixel_count():
    result = classify_sentinel_spatial_support(573, 48080)
    assert result["status"] == "PARTIAL"
    assert result["valid_pixel_fraction"] < 0.02
    assert result["reason"] == "INSUFFICIENT_VALID_SPATIAL_SUPPORT"


def test_sentinel_polygon_support_passes_only_above_count_and_fraction_floors():
    result = classify_sentinel_spatial_support(600, 1000)
    assert result["status"] == "PASSED"
    assert result["valid_pixel_fraction"] == 0.6
    assert result["minimum_valid_pixel_count"] == 25
    assert result["minimum_valid_pixel_fraction"] == 0.25


@pytest.mark.parametrize(
    ("valid", "total"),
    [(24, 100), (25, 1000), (101, 100), (-1, 100), (1, 0), (True, 100)],
)
def test_sentinel_polygon_support_rejects_invalid_or_insufficient_counts(valid, total):
    result = classify_sentinel_spatial_support(valid, total)
    assert result["status"] == "PARTIAL"

def test_chirps_context_rejects_incorrect_daily_date_labels():
    payload = {
        "dataset_version": "3.0",
        "product": "rnl",
        "daily_disaggregation_source": "ECMWF ERA5 reanalysis",
        "spatial_resolution": [0.05, 0.05],
        "records": [
            {"date": "2025-11-01", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-04", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-03", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
        ],
    }
    result = summarize_chirps_point_context(
        payload, 14.540433,
        start_date=date(2025, 11, 1),
        end_date=date(2025, 11, 3),
    )
    assert result["status"] == "UNAVAILABLE"


def test_chirps_context_rejects_missing_or_negative_precipitation_values():
    payload = {
        "dataset_version": "3.0",
        "product": "rnl",
        "daily_disaggregation_source": "ECMWF ERA5 reanalysis",
        "spatial_resolution": [0.05, 0.05],
        "records": [
            {"date": "2025-11-01", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
            {"date": "2025-11-02", "valid_pixel_count": 1, "precipitation_mean_mm": -0.1, "precipitation_unit": "mm/day"},
            {"date": "2025-11-03", "valid_pixel_count": 1, "precipitation_mean_mm": 1.2, "precipitation_unit": "mm/day"},
        ],
    }
    result = summarize_chirps_point_context(
        payload, 14.540433,
        start_date=date(2025, 11, 1),
        end_date=date(2025, 11, 3),
    )
    assert result["status"] == "UNAVAILABLE"


def test_open_meteo_historical_utc_source_is_accepted_when_chirps_is_unavailable(monkeypatch):
    from rainfall_evidence_policy import summarize_multi_source_rainfall

    records = [
        {"date": f"2025-11-0{day}", "precipitation_sum": 1.0}
        for day in (1, 2, 3)
    ]
    monkeypatch.setattr(
        acceptance,
        "fetch_historical_weather",
        lambda *args, **kwargs: {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "provider": "Open-Meteo",
            "dataset": "ERA5-Seamless reanalysis",
            "model_id": "era5_seamless",
            "start_date": "2025-11-01",
            "end_date": "2025-11-03",
            "records": records,
            "timezone": "GMT",
            "api_usage_mode": "NON_COMMERCIAL_FREE_API",
            "data_license": "CC BY 4.0",
            "units": {"precipitation_sum": "mm/day"},
            "requested_latitude": 15.0,
            "requested_longitude": 48.0,
            "grid_cell_latitude": 15.0,
            "grid_cell_longitude": 48.0,
            "cache_status": "NETWORK",
        },
    )
    open_meteo = acceptance._run_open_meteo_historical({
        "center_latitude": 15.0,
        "center_longitude": 48.0,
    })
    assert open_meteo["status"] == "PASSED"
    assert open_meteo["time_standard"] == "UTC"
    assert open_meteo["valid_precipitation_record_count"] == 3

    nasa_power = {
        "status": "PASSED",
        "source_id": "nasa_power_daily",
        "record_count": 3,
        "valid_precipitation_record_count": 3,
        "precipitation_unit": "mm/day",
        "time_standard": "UTC",
        "start_date": "2025-11-01",
        "end_date": "2025-11-03",
        "parcel_average_supported": False,
    }
    summary = acceptance._summarize_chirps_outage_fallback({
        "nasa_power_historical": nasa_power,
        "open_meteo_era5_historical": open_meteo,
    })
    assert summary["status"] == "MULTI_SOURCE_AVAILABLE_WITH_CHIRPS_DEGRADED"
    assert summary["available_distinct_source_count"] == 2
    assert summary["available_independent_lineage_count"] == 2

    unavailable_open_meteo = acceptance._summarize_chirps_outage_fallback({
        "nasa_power_historical": nasa_power,
        "open_meteo_era5_historical": {"status": "UNAVAILABLE"},
    })
    assert unavailable_open_meteo["status"] == "SINGLE_SOURCE_DEGRADED"


def test_historical_provider_failure_report_uses_safe_reason_code_only():
    error = HistoricalWeatherError(
        "Open-Meteo historical weather request failed (ReadTimeout)."
    )
    error.__cause__ = requests.Timeout("sensitive URL and query details")
    result = acceptance._safe_failure(error)
    assert result["status"] == "UNAVAILABLE"
    assert result["reason_code"] == "NETWORK_TIMEOUT"
    assert "sensitive URL" not in str(result)
    assert "ReadTimeout" not in result["detail"]



def test_wapor_context_product_uses_live_mapset_and_independent_rasterio(monkeypatch):
    class FakeRaster:
        mapset_code = "L2-AETI-D"
        raster_code = "WAPOR-3.L2-AETI-D.2026-12-D1"
        metadata = {"measureCaption": "Actual Evapotranspiration and Interception"}

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        def list_mapsets(self):
            return [{"code": "L1-AETI-D"}, {"code": "L2-AETI-D"}]
        def select_raster(self, mapset, as_of_date=None):
            assert mapset == "L2-AETI-D"
            return FakeRaster()
        def summarize_polygon(self, mapset, geometry, raster_code):
            return {
                "mapset_code": mapset, "raster_code": raster_code,
                "unit": "mm/day", "measure_caption": "Actual Evapotranspiration and Interception",
                "temporal_support": {"start_date": "2026-12-01", "end_date": "2026-12-10"},
                "statistics": {"mean": 2.0, "median": 2.0, "minimum": 1.0, "maximum": 3.0},
                "valid_pixel_count": 8, "pixels_inside_polygon": 8,
                "valid_pixel_fraction": 1.0, "geometry_coverage_fraction": 1.0,
                "quality_status": "SPATIAL_SUPPORT_AVAILABLE", "scale_factor": 1.0,
                "scale_offset": 0.0, "spatial_resolution_m": 100.0,
            }

    monkeypatch.setattr(acceptance, "WaPORV3Client", FakeClient)
    monkeypatch.setattr(acceptance, "_independent_rasterio_summary", lambda raster, geometry: {
        "statistics": {"mean": 2.0, "median": 2.0, "minimum": 1.0, "maximum": 3.0},
        "valid_pixel_count": 8, "pixels_inside_polygon": 8,
        "valid_pixel_fraction": 1.0, "geometry_coverage_fraction": 1.0,
        "unit": "mm/day", "scale_factor": 1.0, "scale_offset": 0.0,
    })
    result = acceptance._run_wapor_context_product(
        {"geometry": {"type": "Polygon", "coordinates": []}}, "AETI"
    )
    assert result["status"] == "PASSED"
    assert result["mapset_code"] == "L2-AETI-D"
    assert result["semantic_contract_passed"] is True


def test_wapor_context_product_keeps_wrong_units_unaccepted(monkeypatch):
    class FakeRaster:
        mapset_code = "L2-GBWP-S"
        raster_code = "WAPOR-3.L2-GBWP-S.2026-S1"
        metadata = {}

    class FakeClient:
        def __init__(self, **kwargs):
            pass
        def list_mapsets(self):
            return [{"code": "L2-GBWP-S"}]
        def select_raster(self, mapset, as_of_date=None):
            return FakeRaster()
        def summarize_polygon(self, mapset, geometry, raster_code):
            return {
                "mapset_code": mapset, "raster_code": raster_code,
                "unit": "mm", "measure_caption": "Gross Biomass Water Productivity",
                "temporal_support": {"start_date": "2026-01-01", "end_date": "2026-06-30"},
                "statistics": {"mean": 2.0, "median": 2.0, "minimum": 1.0, "maximum": 3.0},
                "valid_pixel_count": 8, "pixels_inside_polygon": 8,
                "valid_pixel_fraction": 1.0, "geometry_coverage_fraction": 1.0,
                "quality_status": "SPATIAL_SUPPORT_AVAILABLE", "scale_factor": 1.0,
                "scale_offset": 0.0,
            }

    monkeypatch.setattr(acceptance, "WaPORV3Client", FakeClient)
    monkeypatch.setattr(acceptance, "_independent_rasterio_summary", lambda raster, geometry: {
        "statistics": {"mean": 2.0, "median": 2.0, "minimum": 1.0, "maximum": 3.0},
        "valid_pixel_count": 8, "pixels_inside_polygon": 8,
        "valid_pixel_fraction": 1.0, "geometry_coverage_fraction": 1.0,
        "unit": "mm", "scale_factor": 1.0, "scale_offset": 0.0,
    })
    result = acceptance._run_wapor_context_product(
        {"geometry": {"type": "Polygon", "coordinates": []}}, "GBWP"
    )
    assert result["status"] == "INCOMPLETE"
    assert result["semantic_contract_passed"] is False
