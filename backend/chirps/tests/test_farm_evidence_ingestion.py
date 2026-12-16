from datetime import date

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
