from datetime import date, datetime, timedelta, timezone

import pytest

import farm_evidence_ingestion as ingestion
from provider_resilience import clear_provider_cache


class FakeWaPOR:
    def __init__(self):
        self.summarized = []

    def list_mapsets(self):
        return [{"code": "L1-RSM-D", "caption": "Relative soil moisture"}]

    def summarize_polygon(self, mapset_code, geometry, raster_code=None, as_of_date=None):
        selected_raster = raster_code or "L1-RSM-D.2026-12-15"
        self.summarized.append((mapset_code, geometry, selected_raster, as_of_date))
        return {
            "source_id": "fao_wapor_v3_l1",
            "raster_code": selected_raster,
            "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
            "not_direct_root_zone_measurement": True,
        }


@pytest.fixture(autouse=True)
def fake_default_chirps_fetcher(monkeypatch):
    clear_provider_cache()
    def fake_fetcher(geometry, start_date, end_date, product):
        records = []
        day = start_date
        while day <= end_date:
            records.append({
                "date": day.isoformat(),
                "precipitation_mean_mm": 1.25,
                "precipitation_max_mm": 1.25,
                "valid_pixel_count": 1,
                "pixel_count": 1,
            })
            day += timedelta(days=1)
        return {
            "provider": "Climate Hazards Center",
            "dataset": "CHIRPS v3 daily final",
            "dataset_version": "3.0",
            "product": product,
            "records": records,
            "record_count": len(records),
        }

    monkeypatch.setattr(ingestion, "fetch_chirps_v3_geometry", fake_fetcher)

    def fake_soilgrids_fetcher(geometry):
        return fake_soilgrids_evidence(geometry)

    monkeypatch.setattr(
        ingestion, "fetch_soilgrids_water_retention", fake_soilgrids_fetcher
    )
    monkeypatch.setattr(
        ingestion,
        "fetch_historical_weather",
        lambda lat, lon, start, end, now=None: make_historical_payload(
            lat, lon, start, end
        ),
    )
    monkeypatch.setattr(
        ingestion,
        "fetch_historical_forecast",
        lambda lat, lon, start, end, now=None: make_historical_forecast_payload(
            lat, lon, start, end
        ),
    )

    def fake_nasa_power(lat, lon, start, end):
        count = (end - start).days + 1
        records = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "record_status": "COMPLETE",
                "PRECTOTCORR": 1.0,
                "T2M": 25.0,
                "T2M_MAX": 31.0,
                "T2M_MIN": 20.0,
                "RH2M": 50.0,
                "WS10M": 2.0,
                "ALLSKY_SFC_SW_DWN": 5.0,
            }
            for index in range(count)
        ]
        return {
            "source_id": "nasa_power_daily",
            "evidence_class": "MODEL_ESTIMATE",
            "data_kind": "NASA_POWER_GRIDDED_METEOROLOGY_NOT_FIELD_OBSERVATION",
            "requested_latitude": lat,
            "requested_longitude": lon,
            "time_standard": "UTC",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "records": records,
            "units": {},
            "raw_precipitation_is_effective_rainfall": False,
            "et0_provided": False,
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_nasa_power_daily", fake_nasa_power)

    def fake_smap(lat, lon, *, as_of=None, lookback_hours=72):
        return {
            "source_id": "nasa_smap_l4_smgp_v8_harmony_subset",
            "provider": "NASA NSIDC DAAC",
            "dataset": "SMAP L4 Global 3-hourly 9 km EASE-Grid",
            "dataset_short_name": "SPL4SMGP",
            "dataset_version": "8",
            "access_method": "NASA Harmony spatial and variable subset",
            "evidence_class": "MODEL_ESTIMATE",
            "data_kind": "ASSIMILATED_LAND_DATA_MODEL_SOIL_MOISTURE_NOT_FIELD_OBSERVATION",
            "requested_latitude": lat,
            "requested_longitude": lon,
            "nominal_spatial_resolution_m": 9000,
            "temporal_resolution_hours": 3,
            "evidence": {
                "root_zone_soil_moisture_m3_m3": 0.24,
                "surface_soil_moisture_m3_m3": 0.20,
                "root_zone_depth": "0-100 cm vertical average",
                "surface_depth": "0-5 cm vertical average",
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_smap_l4_harmony_subset", fake_smap)

    def fake_smap_daily(lat, lon, start, end):
        count = (end - start).days + 1
        records = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "record_status": "COMPLETE",
                "SFMC": 0.20,
                "RZMC": 0.24,
                "PRMC": 0.23,
                "SFMC_PRCNTL": 45.0,
                "RZMC_PRCNTL": 52.0,
            }
            for index in range(count)
        ]
        return {
            "source_id": "nasa_power_smap_l4_daily",
            "dataset": "SMAP L4 daily UTC surface/root-zone soil moisture",
            "evidence_class": "MODEL_ESTIMATE",
            "time_standard": "UTC",
            "credentials_required": False,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "native_source_grid": "EASE-Grid 2.0, approximately 9 km",
            "delivery_grid": "NASA POWER approximately 0.09 degree latitude/longitude",
            "root_zone_depth": "0-100 cm vertical average",
            "surface_depth": "0-5 cm vertical average",
            "records": records,
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_nasa_power_smap_daily", fake_smap_daily)

    def fake_imerg(lat, lon, target_date=None, *, as_of=None, lookback_days=730):
        actual_date = as_of - timedelta(days=140)
        return {
            "source_id": "gpm_imerg_final_daily_v07",
            "dataset": "GPM IMERG Final Daily V07",
            "version": "07",
            "run_type": "FINAL",
            "target_date": actual_date.isoformat(),
            "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
            "evidence": {
                "precipitation_rate_mm_day": 1.7,
                "valid_half_hourly_sample_count": 48,
                "random_error_mm_day": 0.2,
            },
            "raw_precipitation_is_effective_rainfall": False,
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_gpm_imerg_final_daily", fake_imerg)

    def fake_imerg_half_hourly(lat, lon, target_start):
        return {
            "source_id": "gpm_imerg_final_half_hourly_v07",
            "dataset": "GPM IMERG Final Half-Hourly V07B",
            "version": "07B",
            "run_type": "FINAL",
            "requested_interval_start_utc": target_start.isoformat().replace("+00:00", "Z"),
            "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
            "raw_precipitation_is_effective_rainfall": False,
            "evidence": {
                "time_start_utc": target_start.isoformat().replace("+00:00", "Z"),
                "time_end_utc": (target_start + timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
                "precipitation_rate_mm_hr": 0.4,
                "precipitation_accumulation_mm_30min": 0.2,
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(
        ingestion, "fetch_gpm_imerg_final_half_hourly", fake_imerg_half_hourly
    )

    def fake_imerg_run(lat, lon, target_start, *, run_type, max_lag_hours=0):
        prefix = run_type.lower()
        return {
            "source_id": f"gpm_imerg_{prefix}_half_hourly_v07",
            "dataset": f"GPM IMERG {run_type.title()} Half-Hourly V07",
            "version": "07B",
            "run_type": run_type,
            "evidence_class": "SATELLITE_MULTI_SENSOR_ESTIMATE",
            "raw_precipitation_is_effective_rainfall": False,
            "evidence": {
                "time_start_utc": target_start.isoformat().replace("+00:00", "Z"),
                "time_end_utc": (target_start + timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
                "precipitation_rate_mm_hr": 0.6,
                "precipitation_accumulation_mm_30min": 0.3,
            },
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_gpm_imerg_half_hourly_run", fake_imerg_run)

    def fake_swi(lat, lon, target_date):
        return {
            "source_id": "copernicus_clms_swi_global_1km_daily_v3",
            "dataset": "Global Soil Water Index 1 km Daily V3",
            "target_date": target_date.isoformat(),
            "evidence_class": "MODEL_DERIVED_SOIL_WATER_INDEX",
            "soil_water_index_percent_by_t_days": {
                "2": 45.0, "5": 46.0, "10": 47.0, "15": 48.0,
                "20": 49.0, "40": 50.0, "60": 51.0, "100": 52.0,
            },
            "quality_flag_percent_by_t_days_raw": {
                "2": None, "5": None, "10": None, "15": None,
                "20": None, "40": None, "60": None, "100": None,
            },
            "quality_flags_available": False,
            "quality_fields_status": "NOT_EXPOSED_BY_LIVE_BYOC_COLLECTION",
            "is_volumetric_soil_moisture": False,
            "is_direct_root_zone_depth_measurement": False,
            "t_values_are_temporal_response_days_not_physical_depths": True,
            "operational_recommendation_allowed": False,
        }

    monkeypatch.setattr(ingestion, "fetch_copernicus_swi_daily", fake_swi)


def make_chirps_payload(start_date, end_date, product, value=1.25, nodata_dates=()):
    records = []
    day = start_date
    while day <= end_date:
        if day in nodata_dates:
            records.append({
                "date": day.isoformat(),
                "precipitation_mean_mm": None,
                "precipitation_max_mm": None,
                "pixel_count": 1,
                "valid_pixel_count": 0,
            })
        else:
            records.append({
                "date": day.isoformat(),
                "precipitation_mean_mm": value,
                "precipitation_max_mm": value,
                "pixel_count": 1,
                "valid_pixel_count": 1,
            })
        day += timedelta(days=1)
    return {
        "dataset_version": "3.0",
        "product": product,
        "record_count": len(records),
        "records": records,
    }


def make_historical_payload(
    latitude,
    longitude,
    start_date,
    end_date,
    timezone_name="Asia/Aden",
    missing_dates=(),
):
    records = []
    day = start_date
    while day <= end_date:
        missing = day in missing_dates
        records.append({
            "date": day.isoformat(),
            "record_status": "PARTIAL" if missing else "COMPLETE",
            "precipitation_sum": None if missing else 2.5,
            "et0_fao_evapotranspiration": 4.0,
            "relative_humidity_2m_min": None if missing else 30.0,
            "wind_speed_10m_mean": None if missing else 2.5,
            "temperature_2m_mean": 25.0,
            "temperature_2m_max": 31.0,
            "temperature_2m_min": 20.0,
            "relative_humidity_2m_mean": 55.0,
            "relative_humidity_2m_max": 80.0,
            "wind_speed_10m_max": 4.0,
            "shortwave_radiation_sum": 22.0,
        })
        day += timedelta(days=1)
    return {
        "source_id": "open_meteo_era5_seamless_reanalysis",
        "provider": "Open-Meteo",
        "dataset": "ERA5-Seamless reanalysis (ERA5 + ERA5-Land)",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "REANALYSIS_NOT_FIELD_OBSERVATION",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "timezone": timezone_name,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "recency_status": "PAST_EXPECTED_PUBLICATION_DELAY",
        "units": {
            "temperature_2m_mean": "°C",
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
            "relative_humidity_2m_mean": "%",
            "relative_humidity_2m_max": "%",
            "relative_humidity_2m_min": "%",
            "wind_speed_10m_mean": "m/s",
            "wind_speed_10m_max": "m/s",
            "shortwave_radiation_sum": "MJ/m²/day",
        },
        "records": records,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }



def make_historical_forecast_payload(
    latitude,
    longitude,
    start_date,
    end_date,
    timezone_name="Asia/Aden",
):
    records = []
    day = start_date
    while day <= end_date:
        records.append({
            "date": day.isoformat(),
            "record_status": "COMPLETE",
            "precipitation_sum": 1.5,
            "et0_fao_evapotranspiration": 4.5,
            "temperature_2m_mean": 26.0,
            "temperature_2m_max": 32.0,
            "temperature_2m_min": 21.0,
            "relative_humidity_2m_mean": 54.0,
            "relative_humidity_2m_max": 81.0,
            "relative_humidity_2m_min": 31.0,
            "wind_speed_10m_mean": 2.7,
            "wind_speed_10m_max": 4.5,
            "shortwave_radiation_sum": 23.0,
        })
        day += timedelta(days=1)
    return {
        "source_id": "open_meteo_ecmwf_ifs_historical_forecast",
        "provider": "Open-Meteo / ECMWF",
        "dataset": "Historical Forecast API",
        "model_id": "ecmwf_ifs",
        "model_name": "ECMWF IFS 0.4 degree",
        "evidence_class": "MODEL_ESTIMATE",
        "data_kind": "ARCHIVED_OPERATIONAL_FORECAST_MODEL_OUTPUT",
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "timezone": timezone_name,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "units": {
            "precipitation_sum": "mm/day",
            "et0_fao_evapotranspiration": "mm/day",
            "temperature_2m_mean": "°C",
            "temperature_2m_max": "°C",
            "temperature_2m_min": "°C",
            "relative_humidity_2m_mean": "%",
            "relative_humidity_2m_max": "%",
            "relative_humidity_2m_min": "%",
            "wind_speed_10m_mean": "m/s",
            "wind_speed_10m_max": "m/s",
            "shortwave_radiation_sum": "MJ/m²/day",
        },
        "records": records,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }

def fake_soilgrids_evidence(geometry, successful=36, expected=36, inconsistent_depths=()):
    depth_status = {
        depth: {
            "status": (
                "PHYSICALLY_INCONSISTENT"
                if depth in inconsistent_depths
                else "CONSISTENT_WV0033_ABOVE_WV1500"
            )
        }
        for depth in (
            "0-5cm", "5-15cm", "15-30cm",
            "30-60cm", "60-100cm", "100-200cm",
        )
    }
    return {
        "source_id": "isric_soilgrids_v2_wcs_water_retention",
        "evidence_class": "MODEL_ESTIMATE",
        "geometry_type": geometry["type"],
        "successful_coverage_count": successful,
        "expected_coverage_count": expected,
        "hydraulic_consistency_by_depth": depth_status,
        "operational_recommendation_allowed": False,
    }


def farm(geometry=None):
    return {
        "farm_id": "farm-001",
        "latitude": 15.5,
        "longitude": 48.2,
        "timezone": "Asia/Aden",
        "crop_code": "TOMATO",
        "geometry": geometry,
    }


def polygon():
    return {
        "type": "Polygon",
        "coordinates": [[
            [48.20, 15.50],
            [48.201, 15.50],
            [48.201, 15.501],
            [48.20, 15.501],
            [48.20, 15.50],
        ]],
    }


def test_collection_fetches_weather_and_keeps_satellite_deferred_without_plot(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_WAPOR_MAPSET_CODE", raising=False)
    monkeypatch.delenv("ROOTPULSE_WAPOR_RASTER_CODE", raising=False)
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "records": [{"date": "2026-12-17", "et0_fao_evapotranspiration": 4.2}],
            "raw_precipitation_is_effective_rainfall": False,
        },
        wapor_client_factory=FakeWaPOR,
    )

    assert result["farm_id"] == "farm-001"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"
    assert result["sources"]["sentinel2"]["status"] == "DEFERRED"
    assert result["sources"]["sentinel2"]["reason"] == "FARM_PLOT_POLYGON_NOT_AVAILABLE"
    assert result["sources"]["wapor"]["status"] == "CATALOGUE_AVAILABLE_SELECTION_REQUIRED"
    assert result["operational_recommendation_allowed"] is False
    assert result["cross_source_policy"]["provider_values_averaged"] is False



def test_historical_forecast_is_kept_separate_and_crosschecks_recent_era5_gap():
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        now=now,
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_weather_fetcher=lambda lat, lon, start, end, now=None: {
            **make_historical_payload(lat, lon, start, end),
            "cache_status": "FRESH_CACHE",
            "retrieved_at_utc": "2026-12-17T11:55:00+00:00",
        },
        historical_forecast_fetcher=lambda lat, lon, start, end, now=None: {
            **make_historical_forecast_payload(lat, lon, start, end),
            "cache_status": "NETWORK",
            "retrieved_at_utc": "2026-12-17T11:56:00+00:00",
        },
        wapor_client_factory=FakeWaPOR,
    )

    source = result["sources"]["historical_forecast"]
    assert source["status"] == "AVAILABLE"
    assert source["evidence"]["source_id"] == "open_meteo_ecmwf_ifs_historical_forecast"
    assert source["evidence"]["cache_status"] == "NETWORK"
    assert source["evidence"]["retrieved_at_utc"] == "2026-12-17T11:56:00+00:00"
    era5_evidence = result["sources"]["historical_weather"]["evidence"]
    assert era5_evidence["cache_status"] == "FRESH_CACHE"
    assert era5_evidence["retrieved_at_utc"] == "2026-12-17T11:55:00+00:00"
    assert source["model_comparison_to_era5"]["comparison_type"] == (
        "MODEL_TO_MODEL_DISAGREEMENT_NOT_VALIDATION"
    )
    gap = source["recent_reanalysis_gap_crosscheck"]
    assert gap["gap_day_count"] == 5
    assert len(gap["model_estimate_available_dates"]) == 5
    assert gap["soil_water_state_extended"] is False
    assert source["operational_recommendation_allowed"] is False
    assert result["cross_source_policy"]["historical_forecast_merged_with_era5"] is False
    assert result["cross_source_policy"]["historical_forecast_used_to_extend_root_zone_state"] is False


def test_model_comparison_failure_uses_safe_reason_code_without_raw_exception(monkeypatch):
    from weather_comparison import WeatherComparisonError

    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    def fail_comparison(*_args, **_kwargs):
        raise WeatherComparisonError(
            "private-provider-detail https://provider.example/?token=private-secret"
        )

    monkeypatch.setattr(ingestion, "compare_weather_products", fail_comparison)
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        now=now,
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_weather_fetcher=lambda lat, lon, start, end, now=None: {
            **make_historical_payload(lat, lon, start, end),
            "cache_status": "FRESH_CACHE",
        },
        historical_forecast_fetcher=lambda lat, lon, start, end, now=None: {
            **make_historical_forecast_payload(lat, lon, start, end),
            "cache_status": "NETWORK",
        },
        wapor_client_factory=FakeWaPOR,
    )

    source = result["sources"]["historical_forecast"]
    assert source["status"] == "AVAILABLE"
    assert source["model_comparison_status"] == "DEFERRED"
    assert source["model_comparison_reason"] == "MODEL_COMPARISON_NOT_SAFE"
    assert source["model_comparison_error_type"] == "WeatherComparisonError"
    assert "private-secret" not in str(source)
    assert "provider.example" not in str(source)
    assert "private-provider-detail" not in str(source)


def test_historical_forecast_provider_failure_does_not_block_era5_or_other_sources():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_forecast_fetcher=lambda *args, **kwargs: (
            (_ for _ in ()).throw(RuntimeError("historical forecast offline"))
        ),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["historical_forecast"]["status"] == "UNAVAILABLE"
    assert result["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"

def test_collection_processes_latest_suitable_sentinel_scene_and_wapor_polygon(monkeypatch):
    geometry = polygon()
    fake_wapor = FakeWaPOR()
    monkeypatch.setenv("ROOTPULSE_WAPOR_MAPSET_CODE", "L1-RSM-D")
    monkeypatch.setenv("ROOTPULSE_WAPOR_RASTER_CODE", "L1-RSM-D.2026-12-15")
    stac_calls = []
    processed_calls = []

    def stac_searcher(*args, **kwargs):
        stac_calls.append((args, kwargs))
        return {
            "collection": "sentinel-2-l2a",
            "query": {"cloud_cover_max_percent": 80},
            "items": [
                {"item_id": "older", "acquired_at": "2026-12-01T00:00:00Z"},
                {"item_id": "newer", "acquired_at": "2026-12-15T00:00:00Z"},
            ],
        }

    def processor(item, aoi):
        processed_calls.append(item["item_id"])
        return {
            "status": "USABLE_SURFACE_INDICATORS",
            "item_id": item["item_id"],
            "valid_pixel_count": 30,
            "valid_pixel_fraction": 0.75,
            "root_zone_soil_moisture_estimated": False,
        }

    monkeypatch.setattr(
        ingestion,
        "has_required_sentinel2_assets",
        lambda item: True,
    )
    result = ingestion.collect_farm_evidence(
        farm(geometry),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "records": []},
        stac_searcher=stac_searcher,
        sentinel_processor=processor,
        wapor_client_factory=lambda: fake_wapor,
    )

    assert stac_calls and stac_calls[0][1]["collection"] == "sentinel-2-l2a"
    assert processed_calls == ["newer"]
    assert result["sources"]["sentinel2"]["status"] == "USABLE_SURFACE_INDICATORS"
    assert result["sources"]["wapor"]["status"] == "AVAILABLE"
    assert fake_wapor.summarized == [("L1-RSM-D", geometry, "L1-RSM-D.2026-12-15", date(2026, 12, 17))]


def test_wapor_uses_latest_raster_when_mapset_is_explicit_and_raster_is_unset(monkeypatch):
    geometry = polygon()
    fake_wapor = FakeWaPOR()
    monkeypatch.setenv("ROOTPULSE_WAPOR_MAPSET_CODE", "L1-RSM-D")
    monkeypatch.delenv("ROOTPULSE_WAPOR_RASTER_CODE", raising=False)

    result = ingestion.collect_farm_evidence(
        farm(geometry),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "records": []},
        wapor_client_factory=lambda: fake_wapor,
    )

    source = result["sources"]["wapor"]
    assert source["status"] == "AVAILABLE"
    assert source["raster_selection"] == "LATEST_AVAILABLE_AT_OR_BEFORE_ASSESSMENT_DATE"
    assert source["polygon_summary"]["raster_code"] == "L1-RSM-D.2026-12-15"
    assert fake_wapor.summarized == [
        ("L1-RSM-D", geometry, "L1-RSM-D.2026-12-15", date(2026, 12, 17))
    ]


def test_provider_failure_does_not_block_other_provider_results(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_WAPOR_MAPSET_CODE", raising=False)

    def broken_weather(*args, **kwargs):
        raise RuntimeError("weather provider offline")

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=broken_weather,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["weather"]["status"] == "UNAVAILABLE"
    assert result["sources"]["wapor"]["status"] == "CATALOGUE_AVAILABLE_SELECTION_REQUIRED"
    assert result["sources"]["sentinel2"]["status"] == "DEFERRED"


@pytest.mark.parametrize(
    "bad_farm",
    [
        {**farm(), "latitude": float("nan")},
        {**farm(), "longitude": 181},
        {**farm(), "timezone": "Not/A_Zone"},
        {**farm(), "geometry": {"type": "Point", "coordinates": [48.2, 15.5]}},
    ],
)
def test_invalid_farm_context_is_rejected_before_provider_calls(bad_farm):
    with pytest.raises(ingestion.FarmEvidenceCollectionError):
        ingestion.collect_farm_evidence(
            bad_farm,
            date(2026, 12, 17),
            forecast_fetcher=lambda *args, **kwargs: pytest.fail("provider must not be called"),
        )

def test_timezone_is_resolved_from_weather_before_satellite_date_window(monkeypatch):
    geometry = polygon()
    monkeypatch.delenv("ROOTPULSE_WAPOR_MAPSET_CODE", raising=False)
    observed_window = {}

    def stac_searcher(geometry_arg, start, end, **kwargs):
        observed_window["start"] = start
        observed_window["end"] = end
        return {"collection": "sentinel-2-l2a", "query": {}, "items": []}

    result = ingestion.collect_farm_evidence(
        {**farm(geometry), "timezone": None},
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        stac_searcher=stac_searcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["farm_context"]["timezone"] == "Asia/Aden"
    assert result["farm_context"]["timezone_source"] == "OPEN_METEO"
    # Asia/Aden is UTC+03:00; local midnight must be converted to the prior UTC day.
    assert observed_window["end"].startswith("2026-12-17T20:59:59")
    assert result["sources"]["sentinel2"]["status"] == "NO_SUITABLE_SCENE"

def test_chirps_uses_existing_farm_point_and_conservative_final_publication_window():
    calls = []

    def fetcher(geometry, start_date, end_date, product):
        calls.append((geometry, start_date, end_date, product))
        return make_chirps_payload(start_date, end_date, product, value=3.0)

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    geometry, start_date, end_date, product = calls[0]
    assert geometry == {"type": "Point", "coordinates": [48.2, 15.5]}
    assert end_date == date(2026, 10, 18)
    assert start_date == date(2026, 9, 18)
    assert product == "rnl"
    assert result["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    assert result["sources"]["chirps_v3"]["geometry_type"] == "Point"
    assert result["sources"]["chirps_v3"]["publication_lag_days"] == 60
    assert result["sources"]["chirps_v3"]["raw_precipitation_is_effective_rainfall"] is False
    assert result["cross_source_policy"]["rainfall_sources_averaged"] is False


def test_chirps_uses_confirmed_polygon_when_available_without_replacing_it():
    geometry = polygon()
    calls = []

    def fetcher(request_geometry, start_date, end_date, product):
        calls.append(request_geometry)
        return make_chirps_payload(start_date, end_date, product, value=0.0)

    result = ingestion.collect_farm_evidence(
        farm(geometry),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert calls == [geometry]
    assert result["sources"]["chirps_v3"]["geometry_type"] == "Polygon"
    assert result["sources"]["chirps_v3"]["status"] == "AVAILABLE"


def test_chirps_partial_nodata_is_reported_without_filling_missing_values():
    def fetcher(geometry, start_date, end_date, product):
        return make_chirps_payload(
            start_date,
            end_date,
            product,
            value=0.0,
            nodata_dates={start_date + timedelta(days=1)},
        )

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["chirps_v3"]["status"] == "PARTIAL"
    assert result["sources"]["chirps_v3"]["evidence"]["records"][1]["precipitation_mean_mm"] is None


def test_chirps_failure_isolated_from_weather_and_other_providers():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=lambda *args: (_ for _ in ()).throw(RuntimeError("CHIRPS offline")),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["chirps_v3"]["status"] == "UNAVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"
    assert result["sources"]["wapor"]["status"] == "CATALOGUE_AVAILABLE_SELECTION_REQUIRED"


def test_chirps_temporal_coverage_guard_prevents_invalid_remote_requests():
    calls = []
    result = ingestion.collect_farm_evidence(
        farm(),
        date(1981, 2, 1),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "UTC"},
        chirps_fetcher=lambda *args: calls.append(args),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["chirps_v3"]["status"] == "OUTSIDE_TEMPORAL_COVERAGE"
    assert calls == []

def test_chirps_rejects_incomplete_or_reordered_daily_series():
    start_date = date(2026, 9, 18)
    end_date = date(2026, 10, 18)
    payload = make_chirps_payload(start_date, end_date, "rnl")
    payload["records"].pop(4)
    payload["record_count"] = len(payload["records"])

    with pytest.raises(ingestion.ChirpsV3RemoteError, match="missing, duplicated"):
        ingestion._validate_chirps_daily_payload(payload, start_date, end_date)


def test_chirps_rejects_unexpected_product_and_invalid_pixel_support():
    start_date = date(2026, 9, 18)
    end_date = date(2026, 10, 18)
    payload = make_chirps_payload(start_date, end_date, "unknown")

    with pytest.raises(ingestion.ChirpsV3RemoteError, match="version or daily product"):
        ingestion._validate_chirps_daily_payload(payload, start_date, end_date)

    payload = make_chirps_payload(start_date, end_date, "rnl")
    payload["records"][0]["valid_pixel_count"] = 2
    with pytest.raises(ingestion.ChirpsV3RemoteError, match="pixel support"):
        ingestion._validate_chirps_daily_payload(payload, start_date, end_date)


def test_chirps_rejects_negative_or_non_finite_rainfall_values():
    start_date = date(2026, 9, 18)
    end_date = date(2026, 10, 18)
    payload = make_chirps_payload(start_date, end_date, "rnl")
    payload["records"][0]["precipitation_mean_mm"] = -0.1

    with pytest.raises(ingestion.ChirpsV3RemoteError, match="valid range"):
        ingestion._validate_chirps_daily_payload(payload, start_date, end_date)

def test_soilgrids_uses_saved_farm_point_when_plot_polygon_is_missing():
    calls = []

    def fetcher(geometry):
        calls.append(geometry)
        return fake_soilgrids_evidence(geometry)

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        soilgrids_fetcher=fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert calls == [{"type": "Point", "coordinates": [48.2, 15.5]}]
    assert result["sources"]["soilgrids"]["status"] == "AVAILABLE"
    assert result["sources"]["soilgrids"]["evidence_class"] == "MODEL_ESTIMATE"
    assert result["sources"]["soilgrids"]["operational_recommendation_allowed"] is False


def test_soilgrids_uses_existing_plot_polygon_and_preserves_partial_coverage():
    geometry = polygon()
    calls = []

    def fetcher(request_geometry):
        calls.append(request_geometry)
        return fake_soilgrids_evidence(
            request_geometry, successful=27, expected=36
        )

    result = ingestion.collect_farm_evidence(
        farm(geometry),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=lambda request_geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        soilgrids_fetcher=fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert calls == [geometry]
    assert result["sources"]["soilgrids"]["status"] == "PARTIAL"


def test_soilgrids_outage_does_not_block_other_evidence_sources():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        soilgrids_fetcher=lambda *args: (_ for _ in ()).throw(RuntimeError("WCS unavailable")),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["soilgrids"]["status"] == "UNAVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"
    assert result["sources"]["chirps_v3"]["status"] == "AVAILABLE"

def test_soilgrids_physical_conflict_downgrades_source_status():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        chirps_fetcher=lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        soilgrids_fetcher=lambda geometry: fake_soilgrids_evidence(
            geometry, inconsistent_depths={"30-60cm"}
        ),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["soilgrids"]["status"] == "QUALITY_CONFLICTED"

def test_soilgrids_raster_metadata_conflict_downgrades_source_status():
    def conflicted_soilgrids(geometry):
        evidence = fake_soilgrids_evidence(geometry, successful=35, expected=36)
        evidence["quality_conflict_coverage_count"] = 1
        return evidence

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
        },
        chirps_fetcher=lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        soilgrids_fetcher=conflicted_soilgrids,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["soilgrids"]["status"] == "QUALITY_CONFLICTED"
    assert result["sources"]["soilgrids"]["evidence"]["quality_conflict_coverage_count"] == 1


def test_historical_weather_uses_90_day_window_and_five_day_publication_lag():
    from datetime import datetime, timezone

    calls = []
    fixed_now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    def historical_fetcher(lat, lon, start, end, now=None):
        calls.append((lat, lon, start, end, now))
        return make_historical_payload(lat, lon, start, end)

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
        },
        historical_weather_fetcher=historical_fetcher,
        now=fixed_now,
        wapor_client_factory=FakeWaPOR,
    )

    lat, lon, start, end, passed_now = calls[0]
    assert (lat, lon) == (15.5, 48.2)
    assert end == date(2026, 12, 12)
    assert start == date(2026, 9, 14)
    assert (end - start).days + 1 == 90
    assert passed_now == fixed_now
    assert result["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert result["sources"]["historical_weather"]["daily_water_balance_usable_record_count"] == 90
    assert result["sources"]["historical_weather"]["raw_precipitation_is_effective_rainfall"] is False


def test_historical_weather_is_deferred_when_farm_timezone_cannot_be_resolved():
    calls = []
    no_timezone_farm = {**farm(), "timezone": None}

    result = ingestion.collect_farm_evidence(
        no_timezone_farm,
        date(2026, 12, 17),
        forecast_fetcher=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("weather offline")),
        historical_weather_fetcher=lambda *args, **kwargs: calls.append(args),
        wapor_client_factory=FakeWaPOR,
    )

    assert calls == []
    assert result["sources"]["historical_weather"]["status"] == "DEFERRED"
    assert result["sources"]["historical_weather"]["reason"] == "FARM_TIMEZONE_UNRESOLVED"


def test_historical_weather_partial_days_are_not_filled_or_counted_as_usable():
    def historical_fetcher(lat, lon, start, end, now=None):
        return make_historical_payload(
            lat, lon, start, end,
            missing_dates={start + timedelta(days=4)},
        )

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        historical_weather_fetcher=historical_fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    history = result["sources"]["historical_weather"]
    assert history["status"] == "PARTIAL"
    assert history["daily_water_balance_usable_record_count"] == 89
    assert history["evidence"]["records"][4]["precipitation_sum"] is None


def test_historical_weather_timezone_mismatch_is_quality_conflicted():
    def historical_fetcher(lat, lon, start, end, now=None):
        return make_historical_payload(lat, lon, start, end, timezone_name="UTC")

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        historical_weather_fetcher=historical_fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["historical_weather"]["status"] == "QUALITY_CONFLICTED"
    assert result["sources"]["historical_weather"]["reason"] == "FARM_AND_PROVIDER_TIMEZONES_DIFFER"


def test_historical_weather_failure_does_not_block_chirps_or_soilgrids():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {"freshness": "FRESH", "timezone": "Asia/Aden"},
        historical_weather_fetcher=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("archive offline")),
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["historical_weather"]["status"] == "UNAVAILABLE"
    assert result["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    assert result["sources"]["soilgrids"]["status"] == "AVAILABLE"

def test_historical_payload_rejects_wrong_source_identity_units_and_recent_unpublished_window():
    from historical_weather import HistoricalWeatherError

    start = date(2026, 9, 14)
    end = date(2026, 12, 12)
    payload = make_historical_payload(15.5, 48.2, start, end)

    wrong_source = dict(payload)
    wrong_source["source_id"] = "other_provider"
    with pytest.raises(HistoricalWeatherError, match="source identity"):
        ingestion._validate_historical_weather_payload(
            wrong_source, start, end, 15.5, 48.2
        )

    wrong_units = dict(payload)
    wrong_units["units"] = {
        "precipitation_sum": "mm",
        "et0_fao_evapotranspiration": "mm/day",
    }
    with pytest.raises(HistoricalWeatherError, match="units are unsupported"):
        ingestion._validate_historical_weather_payload(
            wrong_units, start, end, 15.5, 48.2
        )

    unpublished = dict(payload)
    unpublished["recency_status"] = "WITHIN_EXPECTED_PUBLICATION_DELAY"
    with pytest.raises(HistoricalWeatherError, match="publication delay"):
        ingestion._validate_historical_weather_payload(
            unpublished, start, end, 15.5, 48.2
        )


def test_historical_payload_rejects_mismatched_coordinates_and_effective_rainfall_claim():
    from historical_weather import HistoricalWeatherError

    start = date(2026, 9, 14)
    end = date(2026, 12, 12)
    payload = make_historical_payload(15.5, 48.2, start, end)

    wrong_coordinates = dict(payload)
    wrong_coordinates["requested_longitude"] = 48.3
    with pytest.raises(HistoricalWeatherError, match="coordinates do not match"):
        ingestion._validate_historical_weather_payload(
            wrong_coordinates, start, end, 15.5, 48.2
        )

    effective_rainfall_claim = dict(payload)
    effective_rainfall_claim["raw_precipitation_is_effective_rainfall"] = True
    with pytest.raises(HistoricalWeatherError, match="cannot be relabelled"):
        ingestion._validate_historical_weather_payload(
            effective_rainfall_claim, start, end, 15.5, 48.2
        )

def test_collector_preserves_existing_planting_date_without_new_onboarding_fields():
    result = ingestion.collect_farm_evidence(
        {**farm(), "planting_date_iso": "2026-12-01"},
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
        },
        wapor_client_factory=FakeWaPOR,
    )

    assert result["farm_context"]["planting_date_iso"] == "2026-12-01"


def test_collector_rejects_invalid_existing_planting_date_before_provider_calls():
    with pytest.raises(ingestion.FarmEvidenceCollectionError, match="YYYY-MM-DD"):
        ingestion.collect_farm_evidence(
            {**farm(), "planting_date_iso": "01/12/2026"},
            date(2026, 12, 17),
            forecast_fetcher=lambda *args, **kwargs: pytest.fail("provider must not be called"),
        )


def test_mid_season_collection_expands_era5_window_to_existing_crop_stage_start():
    captured = {}

    def historical_fetcher(latitude, longitude, start_date, end_date, now=None):
        captured["start"] = start_date
        captured["end"] = end_date
        return make_historical_payload(latitude, longitude, start_date, end_date)

    result = ingestion.collect_farm_evidence(
        {**farm(), "planting_date_iso": "2026-01-01"},
        date(2026, 4, 15),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_weather_fetcher=historical_fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert captured["start"] == date(2026, 1, 1)
    assert captured["end"] == date(2026, 4, 10)
    assert result["sources"]["historical_weather"]["requested_window_days"] == 100
    assert result["sources"]["historical_weather"]["window_selection_reason"] == (
        "PLANTING_TO_DATE"
    )
    assert result["sources"]["historical_weather"]["stage_windows_context"]["MID_SEASON"]["resolved_stage_code"] == (
        "MID_SEASON"
    )


def test_farm_without_supported_stage_context_keeps_default_historical_window():
    captured = {}

    def historical_fetcher(latitude, longitude, start_date, end_date, now=None):
        captured["start"] = start_date
        captured["end"] = end_date
        return make_historical_payload(latitude, longitude, start_date, end_date)

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_weather_fetcher=historical_fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["historical_weather"]["requested_window_days"] == (
        ingestion.HISTORICAL_WEATHER_WINDOW_DAYS
    )
    assert result["sources"]["historical_weather"]["window_selection_reason"] == (
        "DEFAULT_RECENT_90_DAYS"
    )


def test_late_season_collection_includes_previous_mid_season_climate_window():
    captured = {}

    def historical_fetcher(latitude, longitude, start_date, end_date, now=None):
        captured["start"] = start_date
        captured["end"] = end_date
        return make_historical_payload(latitude, longitude, start_date, end_date)

    result = ingestion.collect_farm_evidence(
        {**farm(), "planting_date_iso": "2026-01-01"},
        date(2026, 4, 30),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        historical_weather_fetcher=historical_fetcher,
        wapor_client_factory=FakeWaPOR,
    )

    assert captured["start"] == date(2026, 1, 1)
    assert captured["end"] == date(2026, 4, 25)
    assert result["sources"]["historical_weather"]["requested_window_days"] == 115
    assert result["sources"]["historical_weather"]["window_selection_reason"] == (
        "PLANTING_TO_DATE"
    )
    assert set(result["sources"]["historical_weather"]["stage_windows_context"]) == {
        "MID_SEASON", "LATE_SEASON"
    }


def test_chirps_rnl_failure_uses_validated_sat_product_without_blending():
    calls = []

    def fetcher(geometry, start_date, end_date, product):
        calls.append(product)
        if product == "rnl":
            raise RuntimeError("primary RNL endpoint unavailable")
        return {
            "provider": "Climate Hazards Center",
            "dataset": "CHIRPS v3 daily final",
            "dataset_version": "3.0",
            "product": "sat",
            "daily_disaggregation_source": "NASA IMERG Late V07",
            "records": [
                {
                    "date": (start_date + timedelta(days=index)).isoformat(),
                    "precipitation_mean_mm": 2.0,
                    "precipitation_max_mm": 2.0,
                    "pixel_count": 1,
                    "valid_pixel_count": 1,
                }
                for index in range((end_date - start_date).days + 1)
            ],
            "record_count": (end_date - start_date).days + 1,
        }

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        chirps_fetcher=fetcher,
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )

    source = result["sources"]["chirps_v3"]
    assert calls == ["rnl", "sat"]
    assert source["status"] == "AVAILABLE"
    assert source["selected_product"] == "sat"
    assert source["evidence"]["product"] == "sat"
    assert source["evidence"]["daily_disaggregation_source"] == "NASA IMERG Late V07"
    assert source["fallback"]["attempted"] is True
    assert source["fallback"]["provider_values_averaged"] is False
    assert source["fallback"]["daily_allocation_is_identical"] is False
    assert source["raw_precipitation_is_effective_rainfall"] is False


def test_chirps_sat_fallback_is_rejected_when_lineage_does_not_match_product():
    def fetcher(geometry, start_date, end_date, product):
        if product == "rnl":
            raise RuntimeError("primary unavailable")
        payload = make_chirps_payload(start_date, end_date, "sat")
        payload["daily_disaggregation_source"] = "ECMWF ERA5 reanalysis"
        return payload

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        chirps_fetcher=fetcher,
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["chirps_v3"]["status"] == "UNAVAILABLE"
    assert result["sources"]["chirps_v3"]["error_type"] == "ChirpsV3RemoteError"


def test_nasa_power_is_collected_as_separate_model_evidence():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )

    source = result["sources"]["nasa_power"]
    assert source["status"] == "AVAILABLE"
    assert source["provider"] == "NASA POWER"
    assert source["evidence"]["source_id"] == "nasa_power_daily"
    assert source["evidence"]["time_standard"] == "UTC"
    assert source["cross_provider_substitution_performed"] is False
    assert source["provider_values_averaged"] is False
    assert source["raw_precipitation_is_effective_rainfall"] is False
    assert source["et0_provided"] is False


def test_nasa_power_failure_does_not_block_other_farm_sources(monkeypatch):
    monkeypatch.setattr(
        ingestion,
        "fetch_nasa_power_daily",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("NASA POWER temporarily unavailable")
        ),
    )
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )

    assert result["sources"]["nasa_power"]["status"] == "UNAVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"
    assert result["sources"]["chirps_v3"]["status"] == "AVAILABLE"


def test_smap_l4_root_zone_and_surface_moisture_are_collected_separately(monkeypatch):
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    source = result["sources"]["smap_l4_native_3hourly"]
    assert source["status"] == "AVAILABLE_WITH_SPATIAL_AND_MODEL_LIMITATIONS"
    assert source["is_direct_root_zone_product"] is True
    assert source["root_zone_depth"] == "0-100 cm vertical average"
    assert source["surface_depth"] == "0-5 cm vertical average"
    assert source["evidence"]["evidence_class"] == "MODEL_ESTIMATE"
    assert source["farm_pixel_is_parcel_average"] is False
    assert source["operational_recommendation_allowed"] is False


def test_smap_polygon_evidence_is_requested_and_preserved_separately(monkeypatch):
    geometry = polygon()
    observed = {}
    def fake_smap(lat, lon, *, as_of, lookback_hours, geometry=None):
        observed["geometry"] = geometry
        return {
            "source_id": "nasa_smap_l4_smgp_v8_harmony_subset",
            "dataset": "SMAP L4 test subset",
            "dataset_short_name": "SPL4SMGP",
            "dataset_version": "8",
            "evidence_class": "MODEL_ESTIMATE",
            "data_kind": "ASSIMILATED_LAND_DATA_MODEL_SOIL_MOISTURE_NOT_FIELD_OBSERVATION",
            "nominal_spatial_resolution_m": 9000,
            "temporal_resolution_hours": 3,
            "operational_recommendation_allowed": False,
            "requested_latitude": lat,
            "requested_longitude": lon,
            "evidence": {
                "root_zone_soil_moisture_m3_m3": 0.24,
                "surface_soil_moisture_m3_m3": 0.20,
            },
            "polygon_evidence": {
                "spatial_method": "CELL_CENTRE_IN_POLYGON_UNWEIGHTED",
                "spatial_support_status": "PARTIAL_SPATIAL_SUPPORT",
                "operational_recommendation_allowed": False,
                "root_zone_mean_m3_m3": None,
                "surface_mean_m3_m3": None,
                "expected_cell_centres_in_polygon": 0,
            },
        }
    monkeypatch.setattr(ingestion, "fetch_smap_l4_harmony_subset", fake_smap)
    result = ingestion.collect_farm_evidence(
        farm(geometry),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    source = result["sources"]["smap_l4_native_3hourly"]
    assert observed["geometry"] == geometry
    assert source["polygon_spatial_support_status"] == "PARTIAL_SPATIAL_SUPPORT"
    assert source["polygon_evidence"]["root_zone_mean_m3_m3"] is None
    assert source["farm_pixel_is_parcel_average"] is False
    assert source["operational_recommendation_allowed"] is False


def test_smap_auth_required_is_reported_without_blocking_other_sources(monkeypatch):
    monkeypatch.setattr(
        ingestion,
        "fetch_smap_l4_harmony_subset",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ingestion.SmapL4Error("NASA_EARTHDATA_TOKEN_REQUIRED")
        ),
    )
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    assert result["sources"]["smap_l4_native_3hourly"]["status"] == "AUTH_REQUIRED"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"
    assert result["sources"]["nasa_power"]["status"] == "AVAILABLE"


def test_power_smap_daily_and_imerg_are_collected_as_separate_sources():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    smap = result["sources"]["smap_l4_daily"]
    assert smap["status"] == "AVAILABLE"
    assert smap["credentials_required"] is False
    assert smap["root_zone_depth"] == "0-100 cm vertical average"
    assert smap["evidence"]["records"][0]["RZMC"] == pytest.approx(0.24)
    assert smap["do_not_merge_with_direct_nsidc_series"] is True

    imerg = result["sources"]["gpm_imerg_final_daily"]
    assert imerg["status"] == "AVAILABLE"
    assert imerg["evidence"]["run_type"] == "FINAL"
    assert imerg["raw_precipitation_is_effective_rainfall"] is False
    assert imerg["provider_values_averaged"] is False

    early = result["sources"]["gpm_imerg_early_half_hourly"]
    late = result["sources"]["gpm_imerg_late_half_hourly"]
    assert early["status"] == "AVAILABLE"
    assert late["status"] == "AVAILABLE"
    assert early["evidence"]["run_type"] == "EARLY"
    assert late["evidence"]["run_type"] == "LATE"
    assert early["latency_class"] == "NEAR_REAL_TIME_EARLY"
    assert late["latency_class"] == "NEAR_REAL_TIME_LATE"
    assert early["provider_values_averaged"] is False
    assert late["cross_provider_substitution_performed"] is False

    imerg_half_hourly = result["sources"]["gpm_imerg_final_half_hourly"]
    assert imerg_half_hourly["status"] == "AVAILABLE"
    assert imerg_half_hourly["evidence"]["run_type"] == "FINAL"
    assert imerg_half_hourly["evidence"]["evidence"]["precipitation_rate_mm_hr"] == pytest.approx(0.4)
    assert imerg_half_hourly["evidence"]["evidence"]["precipitation_accumulation_mm_30min"] == pytest.approx(0.2)
    assert imerg_half_hourly["latency_class"] == "HISTORICAL_FINAL_PRODUCT"
    assert imerg_half_hourly["raw_precipitation_is_effective_rainfall"] is False


def test_gpm_earthdata_auth_required_does_not_block_smap_or_weather(monkeypatch):
    monkeypatch.setattr(
        ingestion,
        "fetch_gpm_imerg_final_daily",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ingestion.GpmImergError("NASA_EARTHDATA_TOKEN_REQUIRED")
        ),
    )
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    assert result["sources"]["gpm_imerg_final_daily"]["status"] == "AUTH_REQUIRED"
    assert result["sources"]["smap_l4_daily"]["status"] == "AVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"


def test_native_smap_harmony_subset_requires_earthdata_token_but_other_sources_continue(monkeypatch):
    monkeypatch.setattr(
        ingestion,
        "fetch_smap_l4_harmony_subset",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ingestion.SmapL4Error("NASA_EARTHDATA_TOKEN_REQUIRED")
        ),
    )
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    assert result["sources"]["smap_l4_native_3hourly"]["status"] == "AUTH_REQUIRED"
    assert result["sources"]["smap_l4_daily"]["status"] == "AVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"


def test_copernicus_swi_keeps_index_t_values_and_quality_flags_separate():
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    source = result["sources"]["copernicus_swi"]
    assert source["status"] == "AVAILABLE_WITH_INDEX_SEMANTIC_LIMITATIONS"
    assert source["is_volumetric_soil_moisture"] is False
    assert source["is_direct_root_zone_measurement"] is False
    assert source["evidence"]["soil_water_index_percent_by_t_days"]["100"] == 52.0
    assert source["evidence"]["quality_flag_percent_by_t_days_raw"]["100"] is None
    assert source["evidence"]["quality_flags_available"] is False
    assert source["evidence"]["quality_fields_status"] == "NOT_EXPOSED_BY_LIVE_BYOC_COLLECTION"
    assert source["provider_values_averaged"] is False


def test_copernicus_swi_auth_required_does_not_block_other_sources(monkeypatch):
    monkeypatch.setattr(
        ingestion,
        "fetch_copernicus_swi_daily",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ingestion.CopernicusSwiError("COPERNICUS_CDSE_OAUTH_CREDENTIALS_REQUIRED")
        ),
    )
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    assert result["sources"]["copernicus_swi"]["status"] == "AUTH_REQUIRED"
    assert result["sources"]["smap_l4_daily"]["status"] == "AVAILABLE"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"


def test_power_smap_daily_empty_pixel_values_are_not_reported_as_available(monkeypatch):
    def no_data(lat, lon, start, end):
        count = (end - start).days + 1
        return {
            "source_id": "nasa_power_smap_l4_daily",
            "dataset": "SMAP L4 daily UTC surface/root-zone soil moisture",
            "evidence_class": "MODEL_ESTIMATE",
            "time_standard": "UTC",
            "credentials_required": False,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "native_source_grid": "EASE-Grid 2.0, approximately 9 km",
            "delivery_grid": "NASA POWER approximately 0.09 degree latitude/longitude",
            "root_zone_depth": "0-100 cm vertical average",
            "surface_depth": "0-5 cm vertical average",
            "records": [
                {
                    "date": (start + timedelta(days=index)).isoformat(),
                    "record_status": "PARTIAL",
                    "SFMC": None, "RZMC": None, "PRMC": None,
                }
                for index in range(count)
            ],
            "operational_recommendation_allowed": False,
        }
    monkeypatch.setattr(ingestion, "fetch_nasa_power_smap_daily", no_data)
    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )
    assert result["sources"]["smap_l4_daily"]["status"] == "NO_VALID_DATA"
    assert result["sources"]["weather"]["status"] == "AVAILABLE"


def test_chirps_v3_cache_is_scoped_to_geometry_and_daily_product():
    calls = []

    def fetcher(geometry, start_date, end_date, product):
        calls.append((geometry, product))
        return make_chirps_payload(start_date, end_date, product, value=3.0)

    common = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "chirps_fetcher": fetcher,
        "wapor_client_factory": FakeWaPOR,
    }
    first_geometry = polygon()
    second_geometry = {
        "type": "Polygon",
        "coordinates": [[
            [48.21, 15.50], [48.211, 15.50], [48.211, 15.501],
            [48.21, 15.501], [48.21, 15.50],
        ]],
    }

    first = ingestion.collect_farm_evidence(farm(first_geometry), **common)
    repeated = ingestion.collect_farm_evidence(farm(first_geometry), **common)
    different_plot = ingestion.collect_farm_evidence(farm(second_geometry), **common)

    assert first["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    assert repeated["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    assert different_plot["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    # Same plot/window/product reuses the validated payload; a different
    # polygon must trigger an independent extraction.
    assert len(calls) == 2
    assert calls[0][0] == first_geometry
    assert calls[1][0] == second_geometry


def test_chirps_v3_invalid_payload_is_not_cached():
    calls = []

    def fetcher(geometry, start_date, end_date, product):
        calls.append(product)
        if len(calls) <= 2:
            return {"dataset_version": "wrong", "product": product, "records": []}
        return make_chirps_payload(start_date, end_date, product, value=3.0)

    kwargs = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "chirps_fetcher": fetcher,
        "wapor_client_factory": FakeWaPOR,
    }
    first = ingestion.collect_farm_evidence(farm(polygon()), **kwargs)
    second = ingestion.collect_farm_evidence(farm(polygon()), **kwargs)

    assert first["sources"]["chirps_v3"]["status"] == "UNAVAILABLE"
    assert second["sources"]["chirps_v3"]["status"] == "AVAILABLE"
    # RNL fails validation on the first attempt and is never cached; the
    # second call fetches RNL again and succeeds.
    assert calls == ["rnl", "sat", "rnl"]


def test_default_sentinel_processor_uses_process_api_with_machine_credentials(monkeypatch):
    observed = {}

    def fake_process(geometry, time_from, time_to, **kwargs):
        observed["geometry"] = geometry
        observed["time_from"] = time_from
        observed["time_to"] = time_to
        observed["kwargs"] = kwargs
        return {"status": "USABLE_SURFACE_INDICATORS"}

    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "client-id")
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(
        ingestion, "fetch_sentinel2_surface_indicators", fake_process
    )
    item = {
        "item_id": "S2A_MSIL2A_20251119T071109",
        "acquired_at": "2025-11-19T07:11:09Z",
    }
    geometry = polygon()

    result = ingestion._default_sentinel_processor(item, geometry)

    assert result["status"] == "USABLE_SURFACE_INDICATORS"
    assert observed["geometry"] == geometry
    assert observed["time_from"] == "2025-11-19T07:10:09Z"
    assert observed["time_to"] == "2025-11-19T07:12:09Z"
    assert observed["kwargs"] == {
        "cloud_cover_max": 80,
        "resolution_m": 20,
        "minimum_valid_pixels": 25,
    }


def test_default_sentinel_processor_rejects_partial_machine_credentials(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "client-id")
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)

    with pytest.raises(
        ingestion.SentinelHubProcessError,
        match="required together",
    ):
        ingestion._default_sentinel_processor(
            {"item_id": "S2A_TEST", "acquired_at": "2025-11-19T07:11:09Z"},
            polygon(),
        )


def test_default_sentinel1_processor_uses_gamma0_terrain_process_api(monkeypatch):
    observed = {}

    def fake_process(geometry, time_from, time_to, **kwargs):
        observed["geometry"] = geometry
        observed["time_from"] = time_from
        observed["time_to"] = time_to
        observed["kwargs"] = kwargs
        return {"status": "USABLE_TERRAIN_CORRECTED_BACKSCATTER"}

    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "client-id")
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(
        ingestion, "fetch_sentinel1_terrain_corrected_backscatter", fake_process
    )
    item = {
        "item_id": "S1A_IW_GRDH_1SDV_20251119T071109",
        "acquired_at": "2025-11-19T07:11:09Z",
    }
    geometry = polygon()

    result = ingestion._default_sentinel1_processor(item, geometry)

    assert result["status"] == "USABLE_TERRAIN_CORRECTED_BACKSCATTER"
    assert observed["geometry"] == geometry
    assert observed["time_from"] == "2025-11-19T07:10:09Z"
    assert observed["time_to"] == "2025-11-19T07:12:09Z"
    assert observed["kwargs"] == {
        "resolution_m": 20,
        "minimum_valid_pixels": 25,
    }


def test_default_sentinel1_processor_requires_complete_machine_credentials(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_CDSE_CLIENT_ID", "client-id")
    monkeypatch.delenv("ROOTPULSE_CDSE_CLIENT_SECRET", raising=False)

    with pytest.raises(
        ingestion.SentinelHubProcessError,
        match="required together",
    ):
        ingestion._default_sentinel1_processor(
            {
                "item_id": "S1A_IW_GRDH_1SDV_TEST",
                "acquired_at": "2025-11-19T07:11:09Z",
            },
            polygon(),
        )


def test_soilgrids_static_cache_is_scoped_to_exact_geometry():
    calls = []

    def fetcher(request_geometry):
        calls.append(request_geometry)
        return fake_soilgrids_evidence(request_geometry)

    common = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "chirps_fetcher": lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        "soilgrids_fetcher": fetcher,
        "wapor_client_factory": FakeWaPOR,
    }
    first_geometry = polygon()
    second_geometry = {
        "type": "Polygon",
        "coordinates": [[
            [48.21, 15.50], [48.211, 15.50], [48.211, 15.501],
            [48.21, 15.501], [48.21, 15.50],
        ]],
    }

    first = ingestion.collect_farm_evidence(farm(first_geometry), **common)
    repeated = ingestion.collect_farm_evidence(farm(first_geometry), **common)
    different_plot = ingestion.collect_farm_evidence(farm(second_geometry), **common)

    assert first["sources"]["soilgrids"]["status"] == "AVAILABLE"
    assert repeated["sources"]["soilgrids"]["status"] == "AVAILABLE"
    assert different_plot["sources"]["soilgrids"]["status"] == "AVAILABLE"
    assert calls == [first_geometry, second_geometry]


def test_soilgrids_malformed_payload_is_not_cached():
    calls = []

    def fetcher(request_geometry):
        calls.append(request_geometry)
        evidence = fake_soilgrids_evidence(request_geometry)
        if len(calls) == 1:
            evidence["source_id"] = "unexpected_source"
        return evidence

    kwargs = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "chirps_fetcher": lambda geometry, start, end, product: make_chirps_payload(
            start, end, product
        ),
        "soilgrids_fetcher": fetcher,
        "wapor_client_factory": FakeWaPOR,
    }

    first = ingestion.collect_farm_evidence(farm(polygon()), **kwargs)
    second = ingestion.collect_farm_evidence(farm(polygon()), **kwargs)

    assert first["sources"]["soilgrids"]["status"] == "UNAVAILABLE"
    assert second["sources"]["soilgrids"]["status"] == "AVAILABLE"
    assert len(calls) == 2


def test_open_meteo_history_caches_are_scoped_to_farm_point_and_window():
    weather_calls = []
    forecast_calls = []

    def weather_fetcher(lat, lon, start, end, now=None):
        weather_calls.append((lat, lon, start, end))
        return make_historical_payload(lat, lon, start, end)

    def archive_fetcher(lat, lon, start, end, now=None):
        forecast_calls.append((lat, lon, start, end))
        return make_historical_forecast_payload(lat, lon, start, end)

    common = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "historical_weather_fetcher": weather_fetcher,
        "historical_forecast_fetcher": archive_fetcher,
        "wapor_client_factory": FakeWaPOR,
    }

    first_farm = farm()
    repeated_farm = farm()
    different_farm = farm()
    different_farm["latitude"] = 15.6

    first = ingestion.collect_farm_evidence(first_farm, **common)
    repeated = ingestion.collect_farm_evidence(repeated_farm, **common)
    different = ingestion.collect_farm_evidence(different_farm, **common)

    assert first["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert repeated["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert different["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert first["sources"]["historical_forecast"]["status"] == "AVAILABLE"
    assert repeated["sources"]["historical_forecast"]["status"] == "AVAILABLE"
    assert different["sources"]["historical_forecast"]["status"] == "AVAILABLE"
    assert len(weather_calls) == 2
    assert len(forecast_calls) == 2


def test_invalid_open_meteo_history_payloads_are_not_cached():
    weather_calls = []
    forecast_calls = []

    def weather_fetcher(lat, lon, start, end, now=None):
        weather_calls.append((lat, lon, start, end))
        payload = make_historical_payload(lat, lon, start, end)
        if len(weather_calls) == 1:
            payload["source_id"] = "unexpected_era5_source"
        return payload

    def archive_fetcher(lat, lon, start, end, now=None):
        forecast_calls.append((lat, lon, start, end))
        payload = make_historical_forecast_payload(lat, lon, start, end)
        if len(forecast_calls) == 1:
            payload["source_id"] = "unexpected_ifs_source"
        return payload

    kwargs = {
        "assessment_date": date(2026, 12, 17),
        "now": datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
        "forecast_fetcher": lambda lat, lon, days: {
            "freshness": "FRESH", "timezone": "Asia/Aden", "records": []
        },
        "historical_weather_fetcher": weather_fetcher,
        "historical_forecast_fetcher": archive_fetcher,
        "wapor_client_factory": FakeWaPOR,
    }

    first = ingestion.collect_farm_evidence(farm(), **kwargs)
    second = ingestion.collect_farm_evidence(farm(), **kwargs)

    assert first["sources"]["historical_weather"]["status"] == "UNAVAILABLE"
    assert second["sources"]["historical_weather"]["status"] == "AVAILABLE"
    assert first["sources"]["historical_forecast"]["status"] == "UNAVAILABLE"
    assert second["sources"]["historical_forecast"]["status"] == "AVAILABLE"
    assert len(weather_calls) == 2
    assert len(forecast_calls) == 2

def test_provider_failure_does_not_persist_raw_exception_text():
    signed_url = "https://provider.example/data?token=private-token-value"
    private_body = "Authorization: Bearer private-bearer-value"
    failure = ingestion._source_failure(
        "Open-Meteo",
        RuntimeError(f"request failed {signed_url}; {private_body}"),
    )

    assert failure["provider"] == "Open-Meteo"
    assert failure["status"] == "UNAVAILABLE"
    assert failure["error_type"] == "RuntimeError"
    assert "private-token-value" not in str(failure)
    assert "private-bearer-value" not in str(failure)
    assert "provider.example" not in str(failure)
    assert failure["detail"] == (
        "Provider failure details omitted for sensitive-data safety."
    )


def test_chirps_transport_failure_does_not_retry_sat_on_same_host():
    calls = []

    def fetcher(geometry, start_date, end_date, product):
        calls.append(product)
        raise ingestion.ChirpsV3RemoteError(
            "Unable to read CHIRPS v3 COG. "
            "Deepest raster/GDAL cause: OSError: Couldn't connect to server"
        )

    result = ingestion.collect_farm_evidence(
        farm(),
        date(2026, 12, 17),
        chirps_fetcher=fetcher,
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [],
        },
        wapor_client_factory=FakeWaPOR,
    )

    source = result["sources"]["chirps_v3"]
    assert calls == ["rnl"]
    assert source["status"] == "UNAVAILABLE"
    assert source["error_type"] == "ChirpsV3RemoteError"
    assert source.get("fallback", {}).get("attempted") is not True


@pytest.mark.parametrize(
    "message",
    [
        "Couldn't connect to server",
        "Connection timed out",
        "Could not resolve host",
        "Network is unreachable",
    ],
)
def test_chirps_transport_failure_classifier(message):
    assert ingestion._is_chirps_transport_failure(
        ingestion.ChirpsV3RemoteError(message)
    )


def test_chirps_product_failure_remains_eligible_for_sat_fallback():
    assert not ingestion._is_chirps_transport_failure(
        RuntimeError("primary RNL endpoint unavailable")
    )



class FakeWaPORMultiProduct(FakeWaPOR):
    def list_mapsets(self):
        return [
            {"code": "L1-RSM-D", "caption": "Relative soil moisture"},
            {"code": "L2-AETI-D", "caption": "Actual Evapotranspiration and Interception"},
            {"code": "L2-GBWP-S", "caption": "Gross Biomass Water Productivity"},
        ]

    def summarize_polygon(self, mapset_code, geometry, raster_code=None, as_of_date=None):
        self.summarized.append((mapset_code, geometry, raster_code, as_of_date))
        variable = mapset_code.split("-")[1]
        return {
            "source_id": "fao_wapor_v3_l2", "mapset_code": mapset_code,
            "variable": variable, "raster_code": f"WAPOR-3.{mapset_code}.2026-S1",
            "unit": "mm/day" if variable == "AETI" else "kg/m3",
            "measure_caption": "Actual Evapotranspiration and Interception" if variable == "AETI" else "Gross Biomass Water Productivity",
            "statistics": {"mean": 2.0, "median": 1.8},
            "temporal_support": {"start_date": "2026-01-01", "end_date": "2026-06-30", "period_code": "2026-S1"},
            "valid_pixel_count": 8, "valid_pixel_fraction": 0.8,
            "geometry_coverage_fraction": 0.95, "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        }


def test_collection_discovers_aeti_and_gbwp_separately_from_live_mapset_catalogue(monkeypatch):
    fake_wapor = FakeWaPORMultiProduct()
    monkeypatch.setenv("ROOTPULSE_WAPOR_MAPSET_CODE", "L1-RSM-D")
    result = ingestion.collect_farm_evidence(
        farm(polygon()),
        date(2026, 12, 17),
        forecast_fetcher=lambda lat, lon, days: {
            "freshness": "FRESH",
            "timezone": "Asia/Aden",
            "records": [{"date": "2026-12-17", "et0_fao_evapotranspiration": 4.2}],
            "raw_precipitation_is_effective_rainfall": False,
        },
        wapor_client_factory=lambda: fake_wapor,
    )
    products = result["sources"]["wapor"]["additional_products"]
    assert products["aeti"]["status"] == "AVAILABLE"
    assert products["aeti"]["mapset_code"] == "L2-AETI-D"
    assert products["gbwp"]["status"] == "AVAILABLE"
    assert products["gbwp"]["mapset_code"] == "L2-GBWP-S"
