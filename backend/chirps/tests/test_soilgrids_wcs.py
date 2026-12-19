from io import BytesIO

import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

import soilgrids_wcs as soil
from provider_resilience import clear_provider_cache


POINT = {"type": "Point", "coordinates": [48.2, 15.5]}
POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [48.2, 15.5],
        [48.201, 15.5],
        [48.201, 15.501],
        [48.2, 15.501],
        [48.2, 15.5],
    ]],
}


class FakeResponse:
    def __init__(self, content, content_type="image/tiff"):
        self.content = content
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        return None


def geotiff_bytes(array, transform=None, nodata=-32768, scale=1.0, offset=0.0):
    values = np.asarray(array, dtype=np.int16)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            height=values.shape[0],
            width=values.shape[1],
            count=1,
            dtype="int16",
            crs="EPSG:4326",
            transform=transform or from_origin(0, 500, 250, 250),
            nodata=nodata,
        ) as dataset:
            dataset.write(values, 1)
            dataset.scales = (scale,)
            dataset.offsets = (offset,)
        return memory.read()


def test_rejects_invalid_geometry_and_non_wgs84_coordinates():
    with pytest.raises(soil.SoilGridsWcsError):
        soil._validate_geometry({"type": "LineString", "coordinates": []})

    with pytest.raises(soil.SoilGridsWcsError, match="WGS84"):
        soil._validate_geometry({
            "type": "Point",
            "coordinates": [240.0, 15.0],
        })


def test_point_sample_converts_soilgrids_mapped_units_to_m3_m3(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Point",
            "coordinates": [125.0, 375.0],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[310]]),
        POINT,
        "Point",
    )

    assert result["status"] == "AVAILABLE"
    assert result["value_m3_m3"] == pytest.approx(0.31)
    assert result["valid_pixel_count"] == 1
    assert result["sampling_method"] == "CONTAINING_PIXEL"
    assert result["raster_resolution"] == [250.0, 250.0]


def test_point_sample_applies_geotiff_band_scale_and_offset(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Point",
            "coordinates": [125.0, 375.0],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[150]], scale=2.0, offset=10.0),
        POINT,
        "Point",
    )

    assert result["status"] == "QUALITY_CONFLICTED"
    assert result["reason"] == "GEOTIFF_SCALE_OFFSET_SEMANTICS_UNVERIFIED"
    assert result["raw_value_mean"] == pytest.approx(150.0)
    assert result["raster_band_scale"] == pytest.approx(2.0)
    assert result["raster_band_offset"] == pytest.approx(10.0)
    assert result["value_m3_m3"] is None


def test_zero_soilgrids_value_is_preserved_and_exposed_as_raw_diagnostic(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Point",
            "coordinates": [125.0, 375.0],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[0]]),
        POINT,
        "Point",
    )

    assert result["status"] == "AVAILABLE"
    assert result["raw_value_min"] == 0.0
    assert result["raw_value_max"] == 0.0
    assert result["mapped_value_mean"] == 0.0
    assert result["value_m3_m3"] == 0.0


def test_polygon_summary_uses_pixel_centers_and_preserves_spatial_range(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Polygon",
            "coordinates": [[
                [0, 0], [500, 0], [500, 500], [0, 500], [0, 0]
            ]],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[300, 320], [340, 360]]),
        POLYGON,
        "Polygon",
    )

    assert result["status"] == "AVAILABLE"
    assert result["pixel_count"] == 4
    assert result["valid_pixel_count"] == 4
    assert result["value_m3_m3"] == pytest.approx(0.33)
    assert result["spatial_min_m3_m3"] == pytest.approx(0.30)
    assert result["spatial_max_m3_m3"] == pytest.approx(0.36)


def test_small_polygon_uses_explicit_centroid_pixel_proxy_when_no_pixel_centers(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Polygon",
            "coordinates": [[
                [100, 100], [120, 100], [120, 120], [100, 120], [100, 100]
            ]],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[280, 300], [320, 340]]),
        POLYGON,
        "Polygon",
    )

    assert result["status"] == "PARTIAL_SPATIAL_SUPPORT"
    assert result["reason"] == "CENTROID_PIXEL_IS_CONTEXT_ONLY_NOT_A_POLYGON_SUMMARY"
    assert result["value_m3_m3"] is None
    assert result["context_value_m3_m3"] == pytest.approx(0.32)
    assert result["spatial_min_m3_m3"] is None
    assert result["spatial_max_m3_m3"] is None
    assert result["pixel_count"] == 0
    assert result["valid_pixel_count"] == 1
    assert result["sampling_method"] == "CENTROID_PIXEL_PROXY_NO_PIXEL_CENTERS"


def test_nodata_is_not_converted_to_zero(monkeypatch):
    monkeypatch.setattr(
        soil,
        "transform_geom",
        lambda src, dst, geometry, precision=3: {
            "type": "Point",
            "coordinates": [125.0, 125.0],
        },
    )
    result = soil._sample_coverage(
        geotiff_bytes([[-32768]]),
        POINT,
        "Point",
    )

    assert result["status"] == "NO_VALID_PIXELS"
    assert result["value_m3_m3"] is None


def test_fetch_coverage_bytes_uses_official_wcs_201_request_and_duplicate_subset_keys(monkeypatch):
    content = geotiff_bytes([[250]])
    observed = {"calls": 0}

    def fake_get(url, params, **kwargs):
        observed["calls"] += 1
        observed["url"] = url
        observed["params"] = params
        observed["kwargs"] = kwargs
        return FakeResponse(content)

    monkeypatch.setattr(soil.requests, "get", fake_get)
    clear_provider_cache()
    result = soil._fetch_coverage_bytes(
        "/map/wv0033.map",
        "wv0033_0-5cm_Q0.5",
        1.0, 2.0, 3.0, 4.0,
    )
    repeated = soil._fetch_coverage_bytes(
        "/map/wv0033.map",
        "wv0033_0-5cm_Q0.5",
        1.0, 2.0, 3.0, 4.0,
    )

    assert result == content
    assert repeated == content
    assert observed["calls"] == 1
    assert observed["url"] == soil.SOILGRIDS_WCS_URL
    assert observed["url"] == soil.SOILGRIDS_WCS_URL
    params = observed["params"]
    assert ("SERVICE", "WCS") in params
    assert ("VERSION", "2.0.1") in params
    assert ("REQUEST", "GetCoverage") in params
    assert ("COVERAGEID", "wv0033_0-5cm_Q0.5") in params
    assert ("SUBSETTINGCRS", soil.SOILGRIDS_PROJECTED_CRS_URI) in params
    assert ("OUTPUTCRS", soil.SOILGRIDS_OUTPUT_CRS_URI) in params
    assert sum(1 for key, _ in params if key == "SUBSET") == 2
    assert observed["kwargs"]["timeout"] == (15, 60)


def test_collection_preserves_all_depth_quantile_layers_and_separate_properties(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))

    def fake_fetch(mapfile, coverage_id, *bounds):
        return coverage_id.encode("ascii")

    def fake_sample(content, geometry, geometry_type):
        text = content.decode("ascii")
        if "Q0.05" in text:
            value = 0.10 if "wv1500" in text else 0.20
        elif "Q0.5" in text:
            value = 0.15 if "wv1500" in text else 0.30
        else:
            value = 0.20 if "wv1500" in text else 0.40
        return {
            "status": "AVAILABLE",
            "value_m3_m3": value,
            "pixel_count": 1,
            "valid_pixel_count": 1,
        }

    monkeypatch.setattr(soil, "_fetch_coverage_bytes", fake_fetch)
    monkeypatch.setattr(soil, "_sample_coverage", fake_sample)

    result = soil.fetch_soilgrids_water_retention(POINT)

    assert result["successful_coverage_count"] == 36
    assert result["expected_coverage_count"] == 36
    assert result["properties"]["wv0033"]["depth_intervals"]["0-5cm"]["status"] == "AVAILABLE"
    assert result["properties"]["wv0033"]["depth_intervals"]["0-5cm"]["quantiles"]["Q0.5"]["value_m3_m3"] == 0.30
    assert result["properties"]["wv1500"]["depth_intervals"]["0-5cm"]["quantiles"]["Q0.5"]["value_m3_m3"] == 0.15
    assert result["operational_recommendation_allowed"] is False


def test_all_centroid_proxy_coverages_remain_partial_not_unavailable(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))
    monkeypatch.setattr(
        soil,
        "_fetch_coverage_bytes",
        lambda mapfile, coverage_id, *args: coverage_id.encode("ascii"),
    )
    monkeypatch.setattr(
        soil,
        "_sample_coverage",
        lambda content, geometry, geometry_type: {
            "status": "PARTIAL_SPATIAL_SUPPORT",
            "value_m3_m3": None,
            "context_value_m3_m3": 0.32,
            "sampling_method": "CENTROID_PIXEL_PROXY_NO_PIXEL_CENTERS",
        },
    )

    result = soil.fetch_soilgrids_water_retention(POLYGON)

    assert result["successful_coverage_count"] == 0
    assert result["partial_spatial_support_coverage_count"] == 36
    assert result["expected_coverage_count"] == 36
    assert result["properties"]["wv0033"]["depth_intervals"]["0-5cm"]["status"] == "PARTIAL"
    assert result["hydraulic_consistency_by_depth"]["0-5cm"]["status"] == "INCOMPLETE"


def test_invalid_quantile_order_is_blocked_not_repaired(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))
    monkeypatch.setattr(
        soil,
        "_fetch_coverage_bytes",
        lambda mapfile, coverage_id, *args: coverage_id.encode("ascii"),
    )

    def fake_sample(content, geometry, geometry_type):
        coverage_id = content.decode("ascii")
        if "wv0033" in coverage_id:
            value = {
                "Q0.05": 0.30,
                "Q0.5": 0.20,
                "Q0.95": 0.40,
            }[next(q for q in soil.PREDICTION_QUANTILES if q in coverage_id)]
        else:
            value = {
                "Q0.05": 0.10,
                "Q0.5": 0.15,
                "Q0.95": 0.20,
            }[next(q for q in soil.PREDICTION_QUANTILES if q in coverage_id)]
        return {"status": "AVAILABLE", "value_m3_m3": value}

    monkeypatch.setattr(soil, "_sample_coverage", fake_sample)
    result = soil.fetch_soilgrids_water_retention(POINT)

    invalid = result["properties"]["wv0033"]["depth_intervals"]["0-5cm"]
    assert invalid["status"] == "INVALID_QUANTILE_ORDER"
    assert all(
        invalid["quantiles"][key]["value_m3_m3"] is None
        for key in soil.PREDICTION_QUANTILES
    )
    assert result["properties"]["wv1500"]["depth_intervals"]["0-5cm"]["status"] == "AVAILABLE"

def test_projected_subset_bbox_uses_custom_homolosine_projection_and_padding(monkeypatch):
    observed = {}

    def fake_transform(src, dst, geometry, precision=3):
        observed["src"] = src
        observed["dst"] = dst
        return {"type": "Point", "coordinates": [1000.0, 2000.0]}

    monkeypatch.setattr(soil, "transform_geom", fake_transform)
    bounds = soil._coverage_bbox_projected(POINT, "Point")

    assert observed["src"] == "EPSG:4326"
    assert observed["dst"] == soil.SOILGRIDS_PROJECTED_CRS
    assert bounds == (-500.0, 500.0, 2500.0, 3500.0)


def test_soilgrids_reports_hydraulic_consistency_without_calculating_taw(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))

    def fake_fetch(mapfile, coverage_id, *bounds):
        return coverage_id.encode("ascii")

    def fake_sample(content, geometry, geometry_type):
        coverage_id = content.decode("ascii")
        if "wv0033" in coverage_id:
            value = 0.30 if "Q0.5" in coverage_id else (
                0.20 if "Q0.05" in coverage_id else 0.40
            )
        else:
            value = 0.15 if "Q0.5" in coverage_id else (
                0.10 if "Q0.05" in coverage_id else 0.20
            )
        return {"status": "AVAILABLE", "value_m3_m3": value}

    monkeypatch.setattr(soil, "_fetch_coverage_bytes", fake_fetch)
    monkeypatch.setattr(soil, "_sample_coverage", fake_sample)
    result = soil.fetch_soilgrids_water_retention(POINT)

    assert result["hydraulic_consistency_by_depth"]["0-5cm"]["status"] == (
        "CONSISTENT_WV0033_ABOVE_WV1500"
    )
    assert "total_available_water_mm" not in result
    assert result["operational_recommendation_allowed"] is False

def test_raster_metadata_quality_conflict_is_preserved_at_depth_level(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))
    monkeypatch.setattr(
        soil,
        "_fetch_coverage_bytes",
        lambda mapfile, coverage_id, *bounds: coverage_id.encode("ascii"),
    )

    def fake_sample(content, geometry, geometry_type):
        coverage_id = content.decode("ascii")
        if coverage_id == "wv0033_0-5cm_Q0.05":
            return {
                "status": "QUALITY_CONFLICTED",
                "reason": "GEOTIFF_SCALE_OFFSET_SEMANTICS_UNVERIFIED",
                "value_m3_m3": None,
            }
        value = 0.30 if "wv0033" in coverage_id else 0.15
        return {"status": "AVAILABLE", "value_m3_m3": value}

    monkeypatch.setattr(soil, "_sample_coverage", fake_sample)
    result = soil.fetch_soilgrids_water_retention(POINT)

    depth = result["properties"]["wv0033"]["depth_intervals"]["0-5cm"]
    assert depth["status"] == "QUALITY_CONFLICTED"
    assert depth["quantiles"]["Q0.05"]["status"] == "QUALITY_CONFLICTED"
    assert depth["quantiles"]["Q0.05"]["value_m3_m3"] is None
    assert result["quality_conflict_coverage_count"] == 1
    assert result["successful_coverage_count"] == 35
    assert result["expected_coverage_count"] == 36


def test_all_soilgrids_metadata_conflicts_are_returned_as_quality_conflicted(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))
    monkeypatch.setattr(
        soil,
        "_fetch_coverage_bytes",
        lambda mapfile, coverage_id, *bounds: coverage_id.encode("ascii"),
    )
    monkeypatch.setattr(
        soil,
        "_sample_coverage",
        lambda content, geometry, geometry_type: {
            "status": "QUALITY_CONFLICTED",
            "reason": "GEOTIFF_SCALE_OFFSET_SEMANTICS_UNVERIFIED",
            "value_m3_m3": None,
        },
    )

    result = soil.fetch_soilgrids_water_retention(POINT)

    assert result["successful_coverage_count"] == 0
    assert result["quality_conflict_coverage_count"] == 36
    assert result["expected_coverage_count"] == 36
    assert all(
        result["properties"][property_code]["depth_intervals"][depth]["status"]
        == "QUALITY_CONFLICTED"
        for property_code in ("wv0033", "wv1500")
        for depth in soil.DEPTH_INTERVALS
    )


def test_wcs_collection_stops_after_three_consecutive_provider_failures(monkeypatch):
    monkeypatch.setattr(soil, "_coverage_bbox_projected", lambda geometry, kind: (1, 2, 3, 4))
    calls = []

    def failed_fetch(mapfile, coverage_id, *bounds):
        calls.append(coverage_id)
        raise soil.SoilGridsWcsError("service unavailable")

    monkeypatch.setattr(soil, "_fetch_coverage_bytes", failed_fetch)

    with pytest.raises(soil.SoilGridsWcsError, match="No SoilGrids water-retention"):
        soil.fetch_soilgrids_water_retention(POINT)

    assert len(calls) == 3
    assert all("wv0033" in coverage_id for coverage_id in calls)
