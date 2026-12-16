from datetime import date, timedelta

import pytest

import farm_evidence_ingestion as ingestion


class FakeWaPOR:
    def __init__(self):
        self.summarized = []

    def list_mapsets(self):
        return [{"code": "L1-RSM-D", "caption": "Relative soil moisture"}]

    def summarize_polygon(self, mapset_code, geometry, raster_code=None):
        self.summarized.append((mapset_code, geometry, raster_code))
        return {
            "source_id": "fao_wapor_v3_l1",
            "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
            "not_direct_root_zone_measurement": True,
        }


@pytest.fixture(autouse=True)
def fake_default_chirps_fetcher(monkeypatch):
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
    assert fake_wapor.summarized == [("L1-RSM-D", geometry, "L1-RSM-D.2026-12-15")]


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
    payload = make_chirps_payload(start_date, end_date, "sat")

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
