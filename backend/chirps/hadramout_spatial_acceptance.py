"""Multi-AOI live spatial acceptance for priority RootPulse evidence sources.

The AOIs are synthetic regional validation windows around documented locations,
not farmer parcels and not field-validation measurements. This script keeps each
provider/product lineage separate and fails closed when required evidence is
missing, stale, spatially unsupported, or inconsistent.
"""
from __future__ import annotations

import json
import math
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from shapely.geometry import Point, shape
import requests

from chirps_v3_remote import fetch_daily_geometry
from historical_weather import HistoricalWeatherError, fetch_historical_weather
from rainfall_evidence_policy import summarize_multi_source_rainfall
from copernicus_stac import search_items
from nasa_power_daily import fetch_nasa_power_daily
from sentinelhub_process_client import (
    SentinelHubProcessError,
    fetch_sentinel1_terrain_corrected_backscatter,
    fetch_sentinel2_surface_indicators,
)
from soilgrids_wcs import (
    DEPTH_INTERVALS,
    PREDICTION_QUANTILES,
    SoilGridsWcsError,
    fetch_soilgrids_water_retention,
)
from wapor_polygon_live_acceptance import _independent_rasterio_summary
from wapor_v3_client import (
    WaPORClientError,
    WaPORV3Client,
)
from weather_forecast import WeatherForecastError, get_forecast


ROOT = Path(__file__).resolve().parent
AOI_PATH = ROOT / "tests" / "fixtures" / "hadramout_validation_aois.geojson"
REPORT_PATH = Path("hadramout_spatial_acceptance_report.json")

CHIRPS_START = date(2025, 11, 1)
CHIRPS_END = date(2025, 11, 3)
SENTINEL_LOOKBACK_DAYS = 180
REQUIRED_AOI_IDS = {
    "coast_mukalla",
    "wadi_seiyun",
    "plateau_jawl_ad_dahirah",
}
REQUIRED_SIZE_CLASSES = {"small", "medium", "large"}
MIN_WAPOR_VALID_PIXELS = 5
MIN_WAPOR_VALID_FRACTION = 0.50
MIN_WAPOR_GEOMETRY_COVERAGE = 0.95
MIN_SENTINEL_VALID_PIXELS = 25
MIN_SENTINEL_VALID_PIXEL_FRACTION = 0.25


def _safe_failure(exc: Exception) -> dict[str, str]:
    """Emit a bounded failure category without provider text, URLs, or credentials."""
    reason_code = "PROVIDER_FAILURE"
    if isinstance(exc, HistoricalWeatherError):
        cause = exc.__cause__
        status = getattr(getattr(cause, "response", None), "status_code", None)
        message = str(exc).lower()
        if isinstance(cause, requests.Timeout):
            reason_code = "NETWORK_TIMEOUT"
        elif isinstance(cause, requests.ConnectionError):
            reason_code = "NETWORK_CONNECTION_FAILURE"
        elif status == 429:
            reason_code = "UPSTREAM_RATE_LIMITED"
        elif status in {408, 425, 500, 502, 503, 504}:
            reason_code = "UPSTREAM_TRANSIENT_HTTP_FAILURE"
        elif status is not None:
            reason_code = "UPSTREAM_HTTP_REJECTION"
        elif "unexpected time zone" in message:
            reason_code = "TIMEZONE_MISMATCH"
        elif "unit" in message:
            reason_code = "UNIT_VALIDATION_FAILURE"
        elif "temperature" in message or "humidity" in message or "wind speed" in message:
            reason_code = "PHYSICAL_RANGE_VALIDATION_FAILURE"
        elif "date" in message or "day" in message:
            reason_code = "DATE_WINDOW_VALIDATION_FAILURE"
        elif "daily object" in message:
            reason_code = "MISSING_DAILY_PAYLOAD"
        elif "request failed" in message:
            reason_code = "UPSTREAM_REQUEST_FAILURE"
        else:
            reason_code = "RESPONSE_VALIDATION_FAILURE"
    return {
        "status": "UNAVAILABLE",
        "error_type": type(exc).__name__,
        "reason_code": reason_code,
        "detail": "Provider failure details omitted for sensitive-data safety.",
    }


MAX_OPEN_METEO_ATTEMPTS = 3
OPEN_METEO_RETRY_DELAYS_SECONDS = (1.0, 2.0)
RETRYABLE_OPEN_METEO_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}


def _is_retryable_open_meteo_error(exc: WeatherForecastError) -> bool:
    cause = exc.__cause__
    if isinstance(cause, (requests.Timeout, requests.ConnectionError)):
        return True
    response = getattr(cause, "response", None)
    status_code = getattr(response, "status_code", None)
    return status_code in RETRYABLE_OPEN_METEO_HTTP_STATUSES


def fetch_open_meteo_with_bounded_retries(
    latitude: float,
    longitude: float,
    *,
    fetcher=None,
    sleep=time.sleep,
) -> tuple[dict[str, Any], int]:
    """Retry only transient transport/server errors; never accept stale data."""
    provider_fetch = fetcher or get_forecast
    last_result: dict[str, Any] | None = None
    for attempt_index in range(MAX_OPEN_METEO_ATTEMPTS):
        attempt_number = attempt_index + 1
        try:
            result = provider_fetch(latitude, longitude, days=7)
        except WeatherForecastError as exc:
            if (
                attempt_number >= MAX_OPEN_METEO_ATTEMPTS
                or not _is_retryable_open_meteo_error(exc)
            ):
                raise
        else:
            last_result = result
            fresh_network_or_cache = (
                result.get("freshness") == "FRESH"
                and result.get("cache_status") in {"NETWORK", "FRESH_CACHE"}
            )
            if fresh_network_or_cache:
                result["acceptance_attempt_count"] = attempt_number
                return result, attempt_number

        if attempt_index < MAX_OPEN_METEO_ATTEMPTS - 1:
            sleep(OPEN_METEO_RETRY_DELAYS_SECONDS[attempt_index])

    if last_result is None:
        raise WeatherForecastError("Open-Meteo produced no usable forecast result.")
    last_result["acceptance_attempt_count"] = MAX_OPEN_METEO_ATTEMPTS
    return last_result, MAX_OPEN_METEO_ATTEMPTS


def load_validation_aois(path: Path = AOI_PATH) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("Hadramout AOI fixture must be a GeoJSON FeatureCollection.")
    features = payload.get("features")
    if not isinstance(features, list):
        raise ValueError("Hadramout AOI fixture has no features array.")

    found: dict[str, dict[str, Any]] = {}
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError("Every AOI entry must be a GeoJSON Feature.")
        properties = feature.get("properties")
        geometry = feature.get("geometry")
        if not isinstance(properties, dict) or not isinstance(geometry, dict):
            raise ValueError("Each AOI requires properties and geometry.")
        aoi_id = properties.get("aoi_id")
        if not isinstance(aoi_id, str) or not aoi_id:
            raise ValueError("Each AOI requires a stable aoi_id.")
        if aoi_id in found:
            raise ValueError(f"Duplicate Hadramout AOI identifier: {aoi_id}")
        polygon = shape(geometry)
        if polygon.geom_type not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"AOI {aoi_id} must be a Polygon or MultiPolygon.")
        if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
            raise ValueError(f"AOI {aoi_id} must be valid and non-empty.")
        longitude = properties.get("center_longitude")
        latitude = properties.get("center_latitude")
        if (
            isinstance(longitude, bool) or isinstance(latitude, bool)
            or not isinstance(longitude, (int, float))
            or not isinstance(latitude, (int, float))
            or not math.isfinite(float(longitude))
            or not math.isfinite(float(latitude))
            or not -180 <= float(longitude) <= 180
            or not -90 <= float(latitude) <= 90
        ):
            raise ValueError(f"AOI {aoi_id} has invalid center coordinates.")
        center_point = Point(float(longitude), float(latitude))
        if not polygon.covers(center_point):
            raise ValueError(f"AOI {aoi_id} center falls outside its polygon.")
        size_class = properties.get("plot_size_class")
        approximate_width_km = properties.get("approximate_width_km")
        if size_class not in REQUIRED_SIZE_CLASSES:
            raise ValueError(f"AOI {aoi_id} has an unsupported plot_size_class.")
        if (
            isinstance(approximate_width_km, bool)
            or not isinstance(approximate_width_km, (int, float))
            or not math.isfinite(float(approximate_width_km))
            or float(approximate_width_km) <= 0
        ):
            raise ValueError(f"AOI {aoi_id} has an invalid approximate_width_km.")
        west, south, east, north = polygon.bounds
        bbox_width_km = (
            (east - west) * 111.32 * math.cos(math.radians(float(latitude)))
        )
        bbox_height_km = (north - south) * 111.32
        if not math.isclose(
            bbox_width_km, float(approximate_width_km),
            rel_tol=0.15, abs_tol=0.05,
        ):
            raise ValueError(
                f"AOI {aoi_id} approximate width does not match its WGS84 geometry."
            )
        found[aoi_id] = {
            "aoi_id": aoi_id,
            "plot_size_class": size_class,
            "approximate_width_km": float(approximate_width_km),
            "bbox_width_km": round(bbox_width_km, 3),
            "bbox_height_km": round(bbox_height_km, 3),
            "zone": properties.get("zone"),
            "zone_label_ar": properties.get("zone_label_ar"),
            "reference_place": properties.get("reference_place"),
            "reference_source": properties.get("reference_source"),
            "center_longitude": float(longitude),
            "center_latitude": float(latitude),
            "geometry": geometry,
        }

    if set(found) != REQUIRED_AOI_IDS:
        raise ValueError(
            "Hadramout AOI fixture must contain exactly the coast, wadi, and plateau windows."
        )
    if {item["plot_size_class"] for item in found.values()} != REQUIRED_SIZE_CLASSES:
        raise ValueError("Hadramout AOIs must cover small, medium, and large plot-size classes.")
    return [found[key] for key in sorted(found)]


def summarize_soilgrids_acceptance(result: dict[str, Any]) -> dict[str, Any]:
    expected = len(("wv0033", "wv1500")) * len(DEPTH_INTERVALS) * len(PREDICTION_QUANTILES)
    if result.get("expected_coverage_count") != expected:
        raise ValueError("SoilGrids response does not enumerate every depth/quantile layer.")

    statuses: Counter[str] = Counter()
    missing_layer_ids = []
    quantile_order_failures = []
    layer_total = 0
    for property_code in ("wv0033", "wv1500"):
        property_result = result.get("properties", {}).get(property_code, {})
        for depth in DEPTH_INTERVALS:
            depth_result = property_result.get("depth_intervals", {}).get(depth, {})
            quantiles = depth_result.get("quantiles", {})
            for quantile in PREDICTION_QUANTILES:
                layer_total += 1
                layer = quantiles.get(quantile)
                coverage_id = f"{property_code}_{depth}_{quantile}"
                if not isinstance(layer, dict):
                    missing_layer_ids.append(coverage_id)
                    statuses["MISSING_LAYER"] += 1
                    continue
                status = str(layer.get("status", "UNKNOWN"))
                statuses[status] += 1
                value = layer.get("value_m3_m3")
                if status != "AVAILABLE" or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                    missing_layer_ids.append(coverage_id)

    for depth in DEPTH_INTERVALS:
        check = result.get("hydraulic_consistency_by_depth", {}).get(depth, {})
        status = check.get("status")
        if status == "PHYSICALLY_INCONSISTENT":
            quantile_order_failures.append(depth)

    all_layers_available = (
        layer_total == expected
        and not missing_layer_ids
        and statuses.get("AVAILABLE", 0) == expected
    )
    hydraulics_consistent = not quantile_order_failures and all(
        result.get("hydraulic_consistency_by_depth", {}).get(depth, {}).get("status")
        == "CONSISTENT_WV0033_ABOVE_WV1500"
        for depth in DEPTH_INTERVALS
    )
    return {
        "status": "PASSED" if all_layers_available and hydraulics_consistent else "INCOMPLETE",
        "expected_layer_count": expected,
        "enumerated_layer_count": layer_total,
        "available_layer_count": statuses.get("AVAILABLE", 0),
        "status_counts": dict(statuses),
        "missing_or_nonavailable_layers": missing_layer_ids,
        "hydraulically_inconsistent_depths": quantile_order_failures,
        "hydraulic_consistency_by_depth": result.get("hydraulic_consistency_by_depth", {}),
        "spatial_resolution": result.get("spatial_resolution"),
        "geometry_type": result.get("geometry_type"),
        "temporal_support": result.get("temporal_support"),
        "not_field_measurement": True,
        "not_current_soil_moisture": True,
        "operational_recommendation_allowed": False,
    }


def compare_wapor_acceptance(client_result: dict[str, Any], independent: dict[str, Any]) -> dict[str, Any]:
    stats = {}
    for key in ("mean", "median", "minimum", "maximum"):
        left = client_result["statistics"][key]
        right = independent["statistics"][key]
        stats[key] = {
            "client": left,
            "independent_rasterio": right,
            "matches": math.isclose(left, right, rel_tol=1e-7, abs_tol=1e-9),
        }
    counts_match = (
        client_result["valid_pixel_count"] == independent["valid_pixel_count"]
        and client_result["pixels_inside_polygon"] == independent["pixels_inside_polygon"]
    )
    unit_matches = client_result["unit"] == independent["unit"]
    scale_matches = math.isclose(
        client_result["scale_factor"], independent["scale_factor"],
        rel_tol=0.0, abs_tol=1e-12,
    )
    offset_matches = math.isclose(
        client_result["scale_offset"], independent["scale_offset"],
        rel_tol=0.0, abs_tol=1e-12,
    )
    coverage_matches = math.isclose(
        client_result["geometry_coverage_fraction"],
        independent["geometry_coverage_fraction"],
        rel_tol=1e-7, abs_tol=1e-9,
    )
    spatial_support = (
        client_result.get("quality_status") == "SPATIAL_SUPPORT_AVAILABLE"
        and client_result.get("valid_pixel_count", 0) >= MIN_WAPOR_VALID_PIXELS
        and client_result.get("valid_pixel_fraction", 0.0) >= MIN_WAPOR_VALID_FRACTION
        and client_result.get("geometry_coverage_fraction", 0.0) >= MIN_WAPOR_GEOMETRY_COVERAGE
    )
    comparisons_match = (
        all(item["matches"] for item in stats.values())
        and counts_match and unit_matches and scale_matches and offset_matches and coverage_matches
    )
    return {
        "status": "PASSED" if spatial_support and comparisons_match else "INCOMPLETE",
        "statistics": stats,
        "pixel_counts_match": counts_match,
        "unit_matches": unit_matches,
        "scale_factor_matches": scale_matches,
        "scale_offset_matches": offset_matches,
        "geometry_coverage_matches": coverage_matches,
        "spatial_support_thresholds": {
            "minimum_valid_pixels": MIN_WAPOR_VALID_PIXELS,
            "minimum_valid_pixel_fraction": MIN_WAPOR_VALID_FRACTION,
            "minimum_geometry_coverage_fraction": MIN_WAPOR_GEOMETRY_COVERAGE,
        },
        "client_result": {
            "mapset_code": client_result.get("mapset_code"),
            "raster_code": client_result.get("raster_code"),
            "unit": client_result.get("unit"),
            "crs": client_result.get("crs"),
            "pixel_size_in_crs_units": client_result.get("pixel_size_in_crs_units"),
            "temporal_support": client_result.get("temporal_support"),
            "scale_factor": client_result.get("scale_factor"),
            "scale_offset": client_result.get("scale_offset"),
            "statistics": client_result.get("statistics"),
            "valid_pixel_count": client_result.get("valid_pixel_count"),
            "pixels_inside_polygon": client_result.get("pixels_inside_polygon"),
            "valid_pixel_fraction": client_result.get("valid_pixel_fraction"),
            "geometry_coverage_fraction": client_result.get("geometry_coverage_fraction"),
            "quality_status": client_result.get("quality_status"),
            "evidence_class": client_result.get("evidence_class"),
            "not_field_measurement": client_result.get("not_field_measurement"),
            "not_direct_root_zone_measurement": client_result.get("not_direct_root_zone_measurement"),
        },
        "operational_recommendation_allowed": False,
    }


def _run_wapor_l1(aoi: dict[str, Any]) -> dict[str, Any]:
    client = WaPORV3Client(timeout_seconds=25, max_pages=20)
    raster = client.select_raster("L1-RSM-D")
    client_result = client.summarize_polygon("L1-RSM-D", aoi["geometry"], raster.raster_code)
    independent = _independent_rasterio_summary(raster, aoi["geometry"])
    result = compare_wapor_acceptance(client_result, independent)
    result["selection"] = {
        "mapset_code": raster.mapset_code,
        "raster_code": raster.raster_code,
        "metadata": {
            key: raster.metadata.get(key)
            for key in ("measureCaption", "measureUnit", "updated", "dimensions", "srs", "noDataValue")
        },
    }
    result["scientific_note"] = (
        "WaPOR relative soil moisture is a remotely sensed/model-derived indicator, "
        "not volumetric water content or direct root-zone moisture."
    )
    return result





def _run_wapor_context_product(aoi: dict[str, Any], variable: str) -> dict[str, Any]:
    """Independently verify AETI/GBWP on one medium regional AOI."""
    if variable not in {"AETI", "GBWP"}:
        raise ValueError("Only AETI and GBWP are supported context products.")
    client = WaPORV3Client(timeout_seconds=25, max_pages=20)
    mapsets = client.list_mapsets()
    suffixes = {"AETI": {"D"}, "GBWP": {"S", "Y"}}[variable]
    codes = {
        item.get("code") for item in mapsets
        if isinstance(item, dict) and isinstance(item.get("code"), str)
    }
    candidates = [
        code for code in codes
        if len(code.split("-")) == 3
        and code.split("-")[0] in {"L1", "L2"}
        and code.split("-")[1] == variable
        and code.split("-")[2] in suffixes
    ]
    candidates.sort(key=lambda code: (
        0 if code.startswith("L2-") else 1,
        0 if code.endswith("-S") else 1,
        code,
    ))
    if not candidates:
        return {
            "status": "MAPSET_NOT_LISTED",
            "variable": variable,
            "reason": "NO_SUPPORTED_PRODUCT_MAPSET_IN_LIVE_CATALOGUE",
            "operational_recommendation_allowed": False,
        }
    mapset_code = candidates[0]
    raster = client.select_raster(mapset_code, as_of_date=date.today())
    client_result = client.summarize_polygon(
        mapset_code, aoi["geometry"], raster.raster_code
    )
    independent = _independent_rasterio_summary(raster, aoi["geometry"])
    comparison = compare_wapor_acceptance(client_result, independent)
    unit = client_result.get("unit")
    unit_key = str(unit or "").strip().lower().replace(" ", "").replace("³", "3").replace("^", "").replace("−", "-").replace("⁻¹", "-1")
    caption = str(client_result.get("measure_caption") or "").lower()
    temporal = client_result.get("temporal_support")
    semantic_ok = False
    if variable == "AETI":
        semantic_ok = (
            unit_key in {"mm/day", "mmd-1", "mmday-1"}
            and ("aeti" in caption or "actual evapotranspiration" in caption)
        )
    else:
        semantic_ok = (
            unit_key in {"kg/m3", "kgm-3", "kgm3-1"}
            and ("gbwp" in caption or "gross biomass water productivity" in caption)
        )
    temporal_ok = isinstance(temporal, dict) and bool(temporal.get("start_date")) and bool(temporal.get("end_date"))
    if temporal_ok:
        try:
            start = date.fromisoformat(str(temporal["start_date"])[:10])
            end = date.fromisoformat(str(temporal["end_date"])[:10])
            temporal_ok = start <= end <= date.today()
            if variable == "AETI":
                temporal_ok = temporal_ok and 1 <= (end - start).days + 1 <= 31
        except (TypeError, ValueError):
            temporal_ok = False
    status = "PASSED" if comparison["status"] == "PASSED" and semantic_ok and temporal_ok else "INCOMPLETE"
    return {
        "status": status,
        "variable": variable,
        "mapset_code": mapset_code,
        "raster_code": raster.raster_code,
        "unit": unit,
        "measure_caption": client_result.get("measure_caption"),
        "temporal_support": temporal,
        "statistics": client_result.get("statistics"),
        "valid_pixel_count": client_result.get("valid_pixel_count"),
        "valid_pixel_fraction": client_result.get("valid_pixel_fraction"),
        "geometry_coverage_fraction": client_result.get("geometry_coverage_fraction"),
        "spatial_resolution_m": client_result.get("spatial_resolution_m"),
        "independent_rasterio_comparison": comparison,
        "semantic_contract_passed": semantic_ok,
        "temporal_contract_passed": temporal_ok,
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "role": (
            "ACTUAL_ET_AND_INTERCEPTION_CONTEXT_NOT_IRRIGATION_REQUIREMENT"
            if variable == "AETI"
            else "GROSS_BIOMASS_WATER_PRODUCTIVITY_NOT_CROP_YIELD"
        ),
        "operational_recommendation_allowed": False,
    }

def _run_soilgrids(aoi: dict[str, Any]) -> dict[str, Any]:
    raw = fetch_soilgrids_water_retention(aoi["geometry"])
    summary = summarize_soilgrids_acceptance(raw)
    summary["coverage_errors"] = raw.get("coverage_errors", [])
    summary["successful_coverage_count"] = raw.get("successful_coverage_count")
    summary["partial_spatial_support_coverage_count"] = raw.get(
        "partial_spatial_support_coverage_count"
    )
    summary["license"] = raw.get("license")
    summary["attribution"] = raw.get("attribution")
    return summary


def _run_open_meteo(aoi: dict[str, Any]) -> dict[str, Any]:
    result, attempt_count = fetch_open_meteo_with_bounded_retries(
        aoi["center_latitude"],
        aoi["center_longitude"],
    )
    records = result.get("records", [])
    valid = (
        result.get("freshness") == "FRESH"
        and result.get("cache_status") in {"NETWORK", "FRESH_CACHE"}
        and len(records) == 7
        and all(
            isinstance(item.get("et0_fao_evapotranspiration"), (int, float))
            and not isinstance(item.get("et0_fao_evapotranspiration"), bool)
            and math.isfinite(float(item["et0_fao_evapotranspiration"]))
            and isinstance(item.get("precipitation_sum"), (int, float))
            and not isinstance(item.get("precipitation_sum"), bool)
            and math.isfinite(float(item["precipitation_sum"]))
            and float(item["et0_fao_evapotranspiration"]) >= 0
            and float(item["precipitation_sum"]) >= 0
            for item in records
        )
    )
    return {
        "status": "PASSED" if valid else ("STALE" if result.get("freshness") == "STALE" else "INCOMPLETE"),
        "provider": result.get("provider"),
        "acceptance_attempt_count": attempt_count,
        "usage_mode": result.get("api_usage_mode"),
        "retrieved_at_utc": result.get("retrieved_at_utc"),
        "forecast_records": len(records),
        "cache_status": result.get("cache_status"),
        "spatial_support_class": "MODEL_GRID_POINT_CONTEXT_NOT_FIELD_STATION",
        "requested_coordinate": {
            "latitude": result.get("requested_latitude"),
            "longitude": result.get("requested_longitude"),
        },
        "returned_model_coordinate": {
            "latitude": result.get("latitude"),
            "longitude": result.get("longitude"),
        },
        "parcel_average_supported": False,
        "freshness": result.get("freshness"),
        "units": result.get("units"),
        "missing_variables": result.get("missing_variables"),
        "raw_precipitation_is_effective_rainfall": False,
        "et0_quality": result.get("et0_quality"),
        "data_license": result.get("data_license"),
        "operational_recommendation_allowed": False,
    }


def _run_nasa_power(aoi: dict[str, Any]) -> dict[str, Any]:
    end_day = datetime.now(timezone.utc).date() - timedelta(days=3)
    start_day = end_day - timedelta(days=2)
    result = fetch_nasa_power_daily(
        aoi["center_latitude"],
        aoi["center_longitude"],
        start_day,
        end_day,
    )
    records = result.get("records", [])
    required_variables = ("T2M", "PRECTOTCORR")
    valid = (
        len(records) == 3
        and all(
            record.get(name) is not None
            for record in records
            for name in required_variables
        )
    )
    return {
        "status": "PASSED" if valid else "INCOMPLETE",
        "source_id": result.get("source_id"),
        "start_date": result.get("start_date"),
        "end_date": result.get("end_date"),
        "record_count": len(records),
        "required_variables": list(required_variables),
        "spatial_support_class": "GRIDDED_POINT_CONTEXT_NOT_FIELD_STATION",
        "requested_coordinate": {
            "latitude": result.get("requested_latitude"),
            "longitude": result.get("requested_longitude"),
        },
        "returned_grid_coordinate": {
            "latitude": result.get("returned_latitude"),
            "longitude": result.get("returned_longitude"),
        },
        "parcel_average_supported": False,
        "units": result.get("units"),
        "time_standard": result.get("time_standard"),
        "et0_provided": result.get("et0_provided"),
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }



def _run_nasa_power_historical(aoi: dict[str, Any]) -> dict[str, Any]:
    result = fetch_nasa_power_daily(
        aoi["center_latitude"], aoi["center_longitude"], CHIRPS_START, CHIRPS_END
    )
    records = result.get("records", [])
    expected_dates = [
        (CHIRPS_START + timedelta(days=index)).isoformat()
        for index in range((CHIRPS_END - CHIRPS_START).days + 1)
    ]
    valid = (
        [item.get("date") for item in records] == expected_dates
        and result.get("units", {}).get("PRECTOTCORR") == "mm/day"
        and result.get("time_standard") == "UTC"
        and all(
            isinstance(item.get("PRECTOTCORR"), (int, float))
            and not isinstance(item.get("PRECTOTCORR"), bool)
            and math.isfinite(float(item["PRECTOTCORR"]))
            and float(item["PRECTOTCORR"]) >= 0
            for item in records
        )
    )
    return {
        "status": "PASSED" if valid else "INCOMPLETE",
        "source_id": result.get("source_id"),
        "provider": result.get("provider"),
        "dataset": result.get("dataset"),
        "start_date": result.get("start_date"),
        "end_date": result.get("end_date"),
        "record_count": len(records),
        "valid_precipitation_record_count": sum(
            isinstance(item.get("PRECTOTCORR"), (int, float))
            and not isinstance(item.get("PRECTOTCORR"), bool)
            and math.isfinite(float(item["PRECTOTCORR"]))
            and float(item["PRECTOTCORR"]) >= 0
            for item in records
        ),
        "precipitation_variable": "PRECTOTCORR",
        "precipitation_unit": result.get("units", {}).get("PRECTOTCORR"),
        "time_standard": result.get("time_standard"),
        "spatial_support_class": "GRIDDED_POINT_CONTEXT_NOT_FIELD_STATION",
        "parcel_average_supported": False,
        "requested_coordinate": {
            "latitude": result.get("requested_latitude"),
            "longitude": result.get("requested_longitude"),
        },
        "returned_grid_coordinate": {
            "latitude": result.get("returned_latitude"),
            "longitude": result.get("returned_longitude"),
        },
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }


def _summarize_chirps_outage_fallback(sources: dict[str, Any]) -> dict[str, Any]:
    """Prove NASA POWER + Open-Meteo can carry rainfall evidence without CHIRPS."""
    return summarize_multi_source_rainfall({
        "chirps_v3": {"status": "UNAVAILABLE"},
        "nasa_power_historical": sources.get("nasa_power_historical", {}),
        "open_meteo_era5_historical": sources.get("open_meteo_era5_historical", {}),
    })


def _run_open_meteo_historical(aoi: dict[str, Any]) -> dict[str, Any]:
    result = fetch_historical_weather(
        aoi["center_latitude"], aoi["center_longitude"],
        CHIRPS_START, CHIRPS_END, timezone_name="GMT",
    )
    records = result.get("records", [])
    expected_dates = [
        (CHIRPS_START + timedelta(days=index)).isoformat()
        for index in range((CHIRPS_END - CHIRPS_START).days + 1)
    ]
    valid = (
        [item.get("date") for item in records] == expected_dates
        and result.get("timezone") == "GMT"
        and result.get("api_usage_mode") == "NON_COMMERCIAL_FREE_API"
        and result.get("data_license") == "CC BY 4.0"
        and result.get("units", {}).get("precipitation_sum") == "mm/day"
        and all(
            isinstance(item.get("precipitation_sum"), (int, float))
            and not isinstance(item.get("precipitation_sum"), bool)
            and math.isfinite(float(item["precipitation_sum"]))
            and float(item["precipitation_sum"]) >= 0
            for item in records
        )
    )
    return {
        "status": "PASSED" if valid else "INCOMPLETE",
        "source_id": result.get("source_id"),
        "provider": result.get("provider"),
        "dataset": result.get("dataset"),
        "model_id": result.get("model_id"),
        "start_date": result.get("start_date"),
        "end_date": result.get("end_date"),
        "record_count": len(records),
        "valid_precipitation_record_count": sum(
            isinstance(item.get("precipitation_sum"), (int, float))
            and not isinstance(item.get("precipitation_sum"), bool)
            and math.isfinite(float(item["precipitation_sum"]))
            and float(item["precipitation_sum"]) >= 0
            for item in records
        ),
        "precipitation_variable": "precipitation_sum",
        "precipitation_unit": result.get("units", {}).get("precipitation_sum"),
        "time_standard": "UTC" if result.get("timezone") == "GMT" else None,
        "spatial_support_class": "MODEL_GRID_POINT_CONTEXT_NOT_FIELD_STATION",
        "parcel_average_supported": False,
        "requested_coordinate": {
            "latitude": result.get("requested_latitude"),
            "longitude": result.get("requested_longitude"),
        },
        "returned_grid_coordinate": {
            "latitude": result.get("grid_cell_latitude"),
            "longitude": result.get("grid_cell_longitude"),
        },
        "cache_status": result.get("cache_status"),
        "usage_mode": result.get("api_usage_mode"),
        "raw_precipitation_is_effective_rainfall": False,
        "operational_recommendation_allowed": False,
    }


def summarize_chirps_point_context(
    result: dict[str, Any],
    latitude: float,
    start_date: date = CHIRPS_START,
    end_date: date = CHIRPS_END,
) -> dict[str, Any]:
    """Describe CHIRPS point values as coarse grid context, never a parcel mean."""
    records = result.get("records", [])
    expected_dates = [
        (start_date + timedelta(days=index)).isoformat()
        for index in range((end_date - start_date).days + 1)
    ]
    def valid_record(record: dict[str, Any]) -> bool:
        value = record.get("precipitation_mean_mm")
        return (
            isinstance(record.get("valid_pixel_count"), int)
            and not isinstance(record.get("valid_pixel_count"), bool)
            and record.get("valid_pixel_count") >= 1
            and record.get("precipitation_unit") == "mm/day"
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
            and float(value) >= 0
        )
    valid = (
        result.get("dataset_version") == "3.0"
        and result.get("product") == "rnl"
        and result.get("daily_disaggregation_source") == "ECMWF ERA5 reanalysis"
        and [record.get("date") for record in records] == expected_dates
        and all(valid_record(record) for record in records)
    )
    cell_height_km = 0.05 * 111.32
    cell_width_km = cell_height_km * math.cos(math.radians(latitude))
    return {
        "status": "COARSE_CONTEXT_ONLY" if valid else "UNAVAILABLE",
        "source_id": "chirps_v3",
        "dataset_version": result.get("dataset_version"),
        "product": result.get("product"),
        "daily_disaggregation_source": result.get("daily_disaggregation_source"),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "record_count": len(records),
        "precipitation_unit": "mm/day",
        "time_standard": "UTC",
        "valid_precipitation_record_count": sum(valid_record(record) for record in records),
        "valid_pixel_counts": [record.get("valid_pixel_count") for record in records],
        "spatial_resolution_degrees": result.get("spatial_resolution"),
        "approximate_grid_cell_width_km_at_aoi_latitude": round(cell_width_km, 3),
        "approximate_grid_cell_height_km": round(cell_height_km, 3),
        "sampling_method": "single_containing_grid_cell_at_aoi_center",
        "parcel_average_supported": False,
        "spatial_support_class": "COARSE_GRID_CONTEXT_NOT_PARCEL_STATISTIC",
        "raw_precipitation_is_effective_rainfall": False,
        "daily_values_are_disaggregated": True,
    }


def _run_chirps(aoi: dict[str, Any]) -> dict[str, Any]:
    point = {
        "type": "Point",
        "coordinates": [aoi["center_longitude"], aoi["center_latitude"]],
    }
    result = fetch_daily_geometry(point, CHIRPS_START, CHIRPS_END, product="rnl")
    return summarize_chirps_point_context(result, aoi["center_latitude"])


def classify_sentinel_spatial_support(
    valid_pixel_count: Any,
    aoi_pixel_count: Any,
) -> dict[str, Any]:
    """Require both an absolute sample count and polygon support fraction."""
    integer_values = (valid_pixel_count, aoi_pixel_count)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in integer_values):
        return {
            "status": "PARTIAL",
            "valid_pixel_count": None,
            "aoi_pixel_count": None,
            "valid_pixel_fraction": None,
            "reason": "INVALID_PIXEL_COUNTS",
        }
    if aoi_pixel_count <= 0 or valid_pixel_count < 0 or valid_pixel_count > aoi_pixel_count:
        return {
            "status": "PARTIAL",
            "valid_pixel_count": valid_pixel_count,
            "aoi_pixel_count": aoi_pixel_count,
            "valid_pixel_fraction": None,
            "reason": "INVALID_PIXEL_COUNTS",
        }
    fraction = valid_pixel_count / aoi_pixel_count
    passed = (
        valid_pixel_count >= MIN_SENTINEL_VALID_PIXELS
        and fraction >= MIN_SENTINEL_VALID_PIXEL_FRACTION
    )
    return {
        "status": "PASSED" if passed else "PARTIAL",
        "valid_pixel_count": valid_pixel_count,
        "aoi_pixel_count": aoi_pixel_count,
        "valid_pixel_fraction": round(fraction, 6),
        "minimum_valid_pixel_count": MIN_SENTINEL_VALID_PIXELS,
        "minimum_valid_pixel_fraction": MIN_SENTINEL_VALID_PIXEL_FRACTION,
        "reason": None if passed else "INSUFFICIENT_VALID_SPATIAL_SUPPORT",
    }


def _run_sentinel(aoi: dict[str, Any], collection: str) -> dict[str, Any]:
    if collection not in {"sentinel-2-l2a", "sentinel-1-grd"}:
        raise ValueError("Unsupported Sentinel collection.")
    now = datetime.now(timezone.utc)
    sentinel_end = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    sentinel_start = (now - timedelta(days=SENTINEL_LOOKBACK_DAYS)).replace(
        microsecond=0
    ).isoformat().replace("+00:00", "Z")
    catalogue = search_items(
        aoi["geometry"],
        sentinel_start,
        sentinel_end,
        collection=collection,
        limit=20,
        cloud_cover_max=80 if collection == "sentinel-2-l2a" else None,
    )
    candidates = [
        item for item in catalogue.get("items", [])
        if item.get("acquired_at")
    ]
    if collection == "sentinel-1-grd":
        candidates = [
            item for item in candidates
            if "IW" in str(item.get("item_id", "")).upper()
            and "DV" in str(item.get("item_id", "")).upper()
        ]
    candidates.sort(
        key=lambda item: (
            item.get("cloud_cover_percent") is None,
            item.get("cloud_cover_percent") if item.get("cloud_cover_percent") is not None else 101,
            item.get("acquired_at", ""),
        )
    )
    if collection == "sentinel-1-grd":
        candidates.sort(key=lambda item: item.get("acquired_at", ""), reverse=True)
    if not candidates:
        return {
            "status": "UNAVAILABLE",
            "collection": collection,
            "candidate_count": 0,
            "reason": "NO_CATALOGUE_SCENES_IN_REQUESTED_WINDOW",
        }

    failures = []
    for item in candidates[:5]:
        try:
            acquired = datetime.fromisoformat(
                str(item["acquired_at"]).replace("Z", "+00:00")
            )
            if collection == "sentinel-2-l2a":
                time_from = (acquired - timedelta(hours=12)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                time_to = (acquired + timedelta(hours=12)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                result = fetch_sentinel2_surface_indicators(
                    aoi["geometry"], time_from, time_to,
                    cloud_cover_max=80, resolution_m=20,
                    minimum_valid_pixels=MIN_SENTINEL_VALID_PIXELS,
                )
            else:
                time_from = (acquired - timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                time_to = (acquired + timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                result = fetch_sentinel1_terrain_corrected_backscatter(
                    aoi["geometry"], time_from, time_to,
                    resolution_m=20,
                    minimum_valid_pixels=MIN_SENTINEL_VALID_PIXELS,
                )
            support = classify_sentinel_spatial_support(
                result.get("valid_pixel_count"),
                result.get("aoi_pixel_count"),
            )
            if support["status"] != "PASSED":
                failures.append({
                    "item_id": item.get("item_id"),
                    "error_type": support["reason"],
                    "valid_pixel_count": support.get("valid_pixel_count"),
                    "aoi_pixel_count": support.get("aoi_pixel_count"),
                    "valid_pixel_fraction": support.get("valid_pixel_fraction"),
                })
                continue
            return {
                "status": "PASSED",
                "collection": collection,
                "catalogue_candidate_count": len(candidates),
                "selected_scene": {
                    "item_id": item.get("item_id"),
                    "acquired_at": item.get("acquired_at"),
                    "cloud_cover_percent": item.get("cloud_cover_percent"),
                },
                **support,
                "grid": result.get("grid"),
                "scientific_guardrails": {
                    "root_zone_soil_moisture_directly_measured": False,
                    "volumetric_soil_moisture_inferred": False,
                    "irrigation_recommendation_allowed": False,
                    "field_accuracy_validated": False,
                },
                "failed_candidate_attempts": failures,
            }
        except (SentinelHubProcessError, ValueError) as exc:
            failures.append({
                "item_id": item.get("item_id"),
                "error_type": type(exc).__name__,
            })
    insufficient_support = any(
        item.get("error_type") == "INSUFFICIENT_VALID_SPATIAL_SUPPORT"
        for item in failures
    )
    return {
        "status": "PARTIAL" if insufficient_support else "UNAVAILABLE",
        "collection": collection,
        "catalogue_candidate_count": len(candidates),
        "reason": (
            "NO_SCENE_MET_MINIMUM_POLYGON_VALID_PIXEL_FRACTION"
            if insufficient_support
            else "NO_SCENE_PRODUCED_MINIMUM_VALID_PIXELS"
        ),
        "spatial_support_thresholds": {
            "minimum_valid_pixel_count": MIN_SENTINEL_VALID_PIXELS,
            "minimum_valid_pixel_fraction": MIN_SENTINEL_VALID_PIXEL_FRACTION,
        },
        "failed_candidate_attempts": failures,
    }


def run_acceptance() -> dict[str, Any]:
    aois = load_validation_aois()
    report: dict[str, Any] = {
        "test": "RootPulse Hadramout multi-AOI spatial and source acceptance",
        "status": "INCOMPLETE",
        "validated_at_utc": datetime.now(timezone.utc).isoformat(),
        "aoi_fixture": "tests/fixtures/hadramout_validation_aois.geojson",
        "aoi_count": len(aois),
        "aoi_policy": "Synthetic regional windows only; not farm parcels or field measurements.",
        "test_periods": {
            "chirps_v3": {"start": CHIRPS_START.isoformat(), "end": CHIRPS_END.isoformat()},
            "multi_source_rainfall_comparison": {
                "start": CHIRPS_START.isoformat(),
                "end": CHIRPS_END.isoformat(),
                "minimum_independent_sources": 2,
                "products_are_not_merged": True,
            },
            "sentinel": {
                "start": (datetime.now(timezone.utc) - timedelta(days=SENTINEL_LOOKBACK_DAYS)).date().isoformat(),
                "end": datetime.now(timezone.utc).date().isoformat(),
                "lookback_days": SENTINEL_LOOKBACK_DAYS,
            },
            "nasa_power": "latest three fully published UTC days (three-day publication lag)",
            "open_meteo": "seven-day forecast at validation-window center",
            "wapor": "latest available raster in explicitly selected mapset L1-RSM-D",
            "soilgrids": "all two hydraulic properties, six native depths, and three prediction quantiles",
        },
        "required_sources": [
            "open_meteo_forecast",
            "nasa_power_daily",
            "rainfall_evidence_multi_source",
            "rainfall_chirps_outage_fallback",
            "sentinel2_l2a",
            "fao_wapor_v3_l1_rsm",
            "soilgrids_v2_water_retention_all_36_layers",
        ],
        "supporting_sources": [
            "chirps_v3",
            "nasa_power_historical",
            "open_meteo_era5_historical",
            "sentinel1_grd",
            "fao_wapor_v3_aeti",
            "fao_wapor_v3_gbwp",
        ],
        "areas": [],
    }

    for aoi in aois:
        area_report: dict[str, Any] = {
            "aoi_id": aoi["aoi_id"],
            "zone": aoi["zone"],
            "zone_label_ar": aoi["zone_label_ar"],
            "plot_size_class": aoi["plot_size_class"],
            "approximate_width_km": aoi["approximate_width_km"],
            "reference_place": aoi["reference_place"],
            "reference_source": aoi["reference_source"],
            "center": {
                "longitude": aoi["center_longitude"],
                "latitude": aoi["center_latitude"],
            },
            "sources": {},
        }

        required_runners = {
            "open_meteo_forecast": lambda: _run_open_meteo(aoi),
            "nasa_power_daily": lambda: _run_nasa_power(aoi),
            "chirps_v3": lambda: _run_chirps(aoi),
            "nasa_power_historical": lambda: _run_nasa_power_historical(aoi),
            "open_meteo_era5_historical": lambda: _run_open_meteo_historical(aoi),
            "sentinel2_l2a": lambda: _run_sentinel(aoi, "sentinel-2-l2a"),
            "fao_wapor_v3_l1_rsm": lambda: _run_wapor_l1(aoi),
            "soilgrids_v2_water_retention_all_36_layers": lambda: _run_soilgrids(aoi),
        }
        for source_id, runner in required_runners.items():
            try:
                area_report["sources"][source_id] = runner()
            except Exception as exc:
                area_report["sources"][source_id] = _safe_failure(exc)

        try:
            area_report["sources"]["sentinel1_grd"] = _run_sentinel(aoi, "sentinel-1-grd")
        except Exception as exc:
            area_report["sources"]["sentinel1_grd"] = _safe_failure(exc)

        # AETI and GBWP are checked on one medium AOI per Hadramout zone to
        # validate actual mapset/unit/period/COG semantics without multiplying
        # expensive raster reads across all nine synthetic AOIs.
        if aoi["plot_size_class"] == "medium":
            for source_id, variable in (
                ("fao_wapor_v3_aeti", "AETI"),
                ("fao_wapor_v3_gbwp", "GBWP"),
            ):
                try:
                    area_report["sources"][source_id] = _run_wapor_context_product(aoi, variable)
                except Exception as exc:
                    area_report["sources"][source_id] = _safe_failure(exc)
        else:
            for source_id in ("fao_wapor_v3_aeti", "fao_wapor_v3_gbwp"):
                area_report["sources"][source_id] = {
                    "status": "SKIPPED_BY_DESIGN",
                    "reason": "MEDIUM_AOI_ONLY_LIVE_CONTEXT_PRODUCT_CHECK",
                }

        area_report["sources"]["rainfall_evidence_multi_source"] = (
            summarize_multi_source_rainfall(area_report["sources"])
        )
        area_report["sources"]["rainfall_chirps_outage_fallback"] = (
            _summarize_chirps_outage_fallback(area_report["sources"])
        )
        required_passed = all(
            area_report["sources"].get(source_id, {}).get("status") in {
                "PASSED",
                "MULTI_SOURCE_AVAILABLE",
                "MULTI_SOURCE_AVAILABLE_WITH_CHIRPS_DEGRADED",
            }
            for source_id in report["required_sources"]
        )
        area_report["required_sources_passed"] = required_passed
        report["areas"].append(area_report)

    report["required_source_status_counts"] = {
        source_id: dict(Counter(
            area["sources"].get(source_id, {}).get("status", "MISSING")
            for area in report["areas"]
        ))
        for source_id in report["required_sources"]
    }
    report["supporting_source_status_counts"] = {
        source_id: dict(Counter(
            area["sources"].get(source_id, {}).get("status", "MISSING")
            for area in report["areas"]
        ))
        for source_id in ("fao_wapor_v3_aeti", "fao_wapor_v3_gbwp")
    }
    report["overall_status"] = (
        "PASSED"
        if all(area.get("required_sources_passed") for area in report["areas"])
        else "INCOMPLETE"
    )
    report["status"] = report["overall_status"]
    report["scientific_guardrails"] = {
        "no_farm_sensor_or_ground_station_required": True,
        "validation_aois_are_not_farm_boundaries": True,
        "soilgrids_is_static_modelled_soil_property_data": True,
        "sentinel_indices_are_surface_indicators": True,
        "wapor_relative_soil_moisture_is_not_volumetric_root_zone_measurement": True,
        "wapor_aeti_is_not_crop_transpiration_or_irrigation_requirement": True,
        "wapor_gbwp_is_not_marketable_yield_or_economic_return": True,
        "chirps_daily_values_are_disaggregated": True,
        "rainfall_products_are_not_merged_or_averaged": True,
        "rainfall_missing_values_are_not_filled_from_other_providers": True,
        "multi_source_rainfall_is_not_a_field_measurement": True,
        "raw_precipitation_is_not_effective_rainfall": True,
        "no_missing_value_is_replaced_with_zero": True,
        "quantitative_irrigation_recommendation_allowed": False,
        "field_accuracy_validated": False,
    }
    return report


def main() -> int:
    try:
        report = run_acceptance()
    except Exception as exc:
        report = {
            "test": "RootPulse Hadramout multi-AOI spatial and source acceptance",
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "detail": str(exc)[:400],
        }
    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report.get("status") == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
