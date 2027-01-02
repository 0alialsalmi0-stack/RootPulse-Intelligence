"""Automatic, provenance-preserving farm evidence collection.

This orchestration layer fetches provider evidence for an already registered
farm. It never invents a parcel boundary, silently averages providers, or
turns satellite indicators into root-zone moisture or irrigation instructions.
"""
from __future__ import annotations

import json
import math
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from shapely.geometry import shape

from weather_forecast import WeatherForecastError, get_forecast
from historical_weather import HistoricalWeatherError, fetch_historical_weather, NORMALIZED_UNITS
from historical_forecast import HistoricalForecastError, fetch_historical_forecast
from weather_comparison import WeatherComparisonError, compare_weather_products
from chirps_v3_remote import ChirpsV3RemoteError, fetch_daily_geometry as fetch_chirps_v3_geometry
from soilgrids_wcs import SoilGridsWcsError, fetch_soilgrids_water_retention
from copernicus_stac import CopernicusStacError, search_items
from sentinel2_pipeline import (
    Sentinel2ProcessingError,
    has_required_sentinel2_assets,
    process_sentinel2_item,
)
from sentinelhub_process_client import (
    SentinelHubProcessError,
    fetch_sentinel1_terrain_corrected_backscatter,
    fetch_sentinel2_surface_indicators,
)
from wapor_v3_client import WaPORClientError, WaPORV3Client
from nasa_power_daily import NasaPowerError, fetch_nasa_power_daily
from smap_l4_client import SmapL4Error, fetch_smap_l4_harmony_subset
from nasa_power_smap_daily import NasaPowerSmapError, fetch_nasa_power_smap_daily
from gpm_imerg_client import GpmImergError, fetch_gpm_imerg_final_daily
from gpm_imerg_half_hourly import (
    GpmImergHalfHourlyError,
    fetch_gpm_imerg_final_half_hourly,
    fetch_gpm_imerg_half_hourly_run,
)
from copernicus_swi_client import CopernicusSwiError, fetch_copernicus_swi_daily
from provider_resilience import cached_provider_call

from crop_phenology import CropPhenologyError, resolve_crop_phenology


CHIRPS_FINAL_PUBLICATION_LAG_DAYS = 60
CHIRPS_MAX_DAYS_PER_REQUEST = 31
CHIRPS_FINAL_START_DATE = date(1981, 1, 1)
HISTORICAL_WEATHER_WINDOW_DAYS = 90
HISTORICAL_WEATHER_PUBLICATION_LAG_DAYS = 5
CHIRPS_TRANSPORT_FAILURE_MARKERS = (
    "couldn't connect to server",
    "could not connect to server",
    "failed to connect",
    "connection timed out",
    "connection timeout",
    "could not resolve host",
    "temporary failure in name resolution",
    "name or service not known",
    "network is unreachable",
    "no route to host",
    "connection refused",
    "ssl connection timeout",
)


def _is_chirps_transport_failure(error: Exception) -> bool:
    """Avoid retrying CHIRPS SAT against the same host after a transport failure."""
    message = str(error).lower()
    return any(marker in message for marker in CHIRPS_TRANSPORT_FAILURE_MARKERS)


class FarmEvidenceCollectionError(ValueError):
    """Raised when the farm context itself is invalid."""


def _default_sentinel_processor(item: dict, geometry: dict) -> dict:
    """Use AOI-limited Process API with machine credentials; otherwise use direct assets."""
    client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
    client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
    user_name = os.getenv("CDSE_USERNAME", "").strip()
    user_password = os.getenv("CDSE_PASSWORD", "")
    if client_id or client_secret or user_name or user_password:
        acquired_at = item.get("acquired_at")
        if not isinstance(acquired_at, str) or not acquired_at:
            raise SentinelHubProcessError(
                "Sentinel-2 STAC scene has no acquisition timestamp."
            )
        try:
            acquired = datetime.fromisoformat(acquired_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise SentinelHubProcessError(
                "Sentinel-2 STAC acquisition timestamp is invalid."
            ) from exc
        if acquired.tzinfo is None:
            acquired = acquired.replace(tzinfo=timezone.utc)
        time_from = (acquired - timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        time_to = (acquired + timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return fetch_sentinel2_surface_indicators(
            geometry,
            time_from,
            time_to,
            cloud_cover_max=80,
            resolution_m=20,
            minimum_valid_pixels=25,
        )
    return process_sentinel2_item(item, geometry)


def _default_sentinel1_processor(item: dict, geometry: dict) -> dict:
    """Request terrain-corrected gamma0 VV/VH for the exact scene time window."""
    client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
    client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
    user_name = os.getenv("CDSE_USERNAME", "").strip()
    user_password = os.getenv("CDSE_PASSWORD", "")
    if not (client_id or client_secret or user_name or user_password):
        raise SentinelHubProcessError(
            "Sentinel-1 Process API requires CDSE machine or user credentials."
        )
    acquired_at = item.get("acquired_at")
    if not isinstance(acquired_at, str) or not acquired_at:
        raise SentinelHubProcessError(
            "Sentinel-1 STAC scene has no acquisition timestamp."
        )
    try:
        acquired = datetime.fromisoformat(acquired_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SentinelHubProcessError(
            "Sentinel-1 STAC acquisition timestamp is invalid."
        ) from exc
    if acquired.tzinfo is None:
        acquired = acquired.replace(tzinfo=timezone.utc)
    time_from = (acquired - timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    time_to = (acquired + timedelta(seconds=60)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return fetch_sentinel1_terrain_corrected_backscatter(
        geometry,
        time_from,
        time_to,
        resolution_m=20,
        minimum_valid_pixels=25,
    )


def _validate_coordinate(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise FarmEvidenceCollectionError(f"{label} must be a finite number.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FarmEvidenceCollectionError(f"{label} must be a finite number.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise FarmEvidenceCollectionError(f"{label} is outside its valid range.")
    return number


def _validate_geometry(geometry: dict | None) -> dict | None:
    if geometry is None:
        return None
    if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise FarmEvidenceCollectionError("farm.geometry must be a GeoJSON Polygon or MultiPolygon.")
    try:
        polygon = shape(geometry)
    except Exception as exc:
        raise FarmEvidenceCollectionError("farm.geometry is invalid GeoJSON.") from exc
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise FarmEvidenceCollectionError("farm.geometry must be valid and non-empty.")
    west, south, east, north = polygon.bounds
    if west < -180 or east > 180 or south < -90 or north > 90:
        raise FarmEvidenceCollectionError("farm.geometry must use WGS84 longitude/latitude.")
    return geometry


def _source_failure(provider: str, exc: Exception) -> dict:
    # Exception text may contain signed URLs, credentials, or provider payloads.
    # Persist only the exception class; never retain raw provider error messages.
    return {
        "provider": provider,
        "status": "UNAVAILABLE",
        "error_type": type(exc).__name__,
        "detail": "Provider failure details omitted for sensitive-data safety.",
    }


def _validate_chirps_daily_payload(payload, start_date, end_date, expected_product=None):
    """Validate source identity, daily coverage, pixel support and values."""
    if not isinstance(payload, dict):
        raise ChirpsV3RemoteError("CHIRPS adapter returned a malformed payload.")
    product = payload.get("product")
    if (
        payload.get("dataset_version") != "3.0"
        or product not in {"rnl", "sat"}
        or (expected_product is not None and product != expected_product)
    ):
        raise ChirpsV3RemoteError("CHIRPS dataset version or daily product is unexpected.")
    expected_disaggregation = (
        "ECMWF ERA5 reanalysis" if product == "rnl"
        else "NASA IMERG Late V07"
    )
    if payload.get("daily_disaggregation_source") not in (None, expected_disaggregation):
        raise ChirpsV3RemoteError("CHIRPS daily disaggregation lineage does not match the product.")
    records = payload.get("records")
    if not isinstance(records, list) or not records:
        raise ChirpsV3RemoteError("CHIRPS adapter returned no daily records.")

    expected_dates = [
        (start_date + timedelta(days=index)).isoformat()
        for index in range((end_date - start_date).days + 1)
    ]
    actual_dates = []
    valid_records = []
    for record in records:
        if not isinstance(record, dict):
            raise ChirpsV3RemoteError("CHIRPS daily record is malformed.")
        record_date = record.get("date")
        if not isinstance(record_date, str):
            raise ChirpsV3RemoteError("CHIRPS daily record has no ISO date.")
        try:
            parsed_date = date.fromisoformat(record_date)
        except ValueError as exc:
            raise ChirpsV3RemoteError("CHIRPS daily record date is invalid.") from exc
        if parsed_date.isoformat() != record_date:
            raise ChirpsV3RemoteError("CHIRPS daily record date is not canonical ISO format.")
        actual_dates.append(record_date)

        pixel_count = record.get("pixel_count")
        valid_pixel_count = record.get("valid_pixel_count")
        if (
            isinstance(pixel_count, bool)
            or not isinstance(pixel_count, int)
            or pixel_count < 0
            or isinstance(valid_pixel_count, bool)
            or not isinstance(valid_pixel_count, int)
            or valid_pixel_count < 0
            or valid_pixel_count > pixel_count
        ):
            raise ChirpsV3RemoteError("CHIRPS pixel support metadata is invalid.")

        mean_value = record.get("precipitation_mean_mm")
        maximum_value = record.get("precipitation_max_mm")
        if valid_pixel_count == 0:
            if mean_value is not None or maximum_value is not None:
                raise ChirpsV3RemoteError("CHIRPS values must remain null when no valid pixels exist.")
            continue

        numbers = []
        for value, label in (
            (mean_value, "precipitation_mean_mm"),
            (maximum_value, "precipitation_max_mm"),
        ):
            if isinstance(value, bool):
                raise ChirpsV3RemoteError(f"CHIRPS {label} must be numeric.")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ChirpsV3RemoteError(f"CHIRPS {label} is missing or invalid.") from exc
            if not math.isfinite(number) or not 0 <= number <= 1000:
                raise ChirpsV3RemoteError(f"CHIRPS {label} is outside its valid range.")
            numbers.append(number)
        if numbers[0] > numbers[1] + 1e-9:
            raise ChirpsV3RemoteError("CHIRPS spatial mean exceeds spatial maximum.")
        valid_records.append(record)

    if actual_dates != expected_dates:
        raise ChirpsV3RemoteError("CHIRPS daily records are missing, duplicated, unordered or out of range.")
    if payload.get("record_count", len(records)) != len(records):
        raise ChirpsV3RemoteError("CHIRPS record_count does not match its records.")
    return records, valid_records


def _validate_historical_weather_payload(
    payload: Any,
    start_date: date,
    end_date: date,
    latitude: float,
    longitude: float,
) -> tuple[list[dict], int, int]:
    if not isinstance(payload, dict):
        raise HistoricalWeatherError("Historical weather adapter returned a malformed result.")
    if payload.get("source_id") != "open_meteo_era5_seamless_reanalysis":
        raise HistoricalWeatherError("Unexpected historical weather source identity.")
    if payload.get("evidence_class") != "MODEL_ESTIMATE":
        raise HistoricalWeatherError("Historical ERA5 evidence must remain MODEL_ESTIMATE.")
    if payload.get("data_kind") != "REANALYSIS_NOT_FIELD_OBSERVATION":
        raise HistoricalWeatherError("Historical ERA5 data kind is not correctly classified.")
    if payload.get("raw_precipitation_is_effective_rainfall") is not False:
        raise HistoricalWeatherError("Historical raw precipitation cannot be relabelled effective rainfall.")
    if payload.get("operational_recommendation_allowed") is not False:
        raise HistoricalWeatherError("Historical reanalysis cannot authorize operational recommendations.")
    if payload.get("start_date") != start_date.isoformat() or payload.get("end_date") != end_date.isoformat():
        raise HistoricalWeatherError("Historical weather date window does not match the request.")
    try:
        requested_latitude = float(payload.get("requested_latitude"))
        requested_longitude = float(payload.get("requested_longitude"))
    except (TypeError, ValueError) as exc:
        raise HistoricalWeatherError("Historical weather requested coordinates are invalid.") from exc
    if (
        not math.isfinite(requested_latitude)
        or not math.isfinite(requested_longitude)
        or abs(requested_latitude - latitude) > 1e-6
        or abs(requested_longitude - longitude) > 1e-6
    ):
        raise HistoricalWeatherError("Historical weather coordinates do not match the farm.")
    units = payload.get("units")
    if not isinstance(units, dict) or (
        units.get("precipitation_sum") != "mm/day"
        or units.get("et0_fao_evapotranspiration") != "mm/day"
    ):
        raise HistoricalWeatherError("Historical precipitation or ET0 units are unsupported.")
    climate_units_present = (
        "relative_humidity_2m_min" in units
        or "wind_speed_10m_mean" in units
    )
    if climate_units_present and (
        units.get("relative_humidity_2m_min") != "%"
        or units.get("wind_speed_10m_mean") != "m/s"
    ):
        raise HistoricalWeatherError("Historical RHmin or mean wind units are unsupported.")
    if payload.get("recency_status") != "PAST_EXPECTED_PUBLICATION_DELAY":
        raise HistoricalWeatherError("Historical weather window is inside the provider publication delay.")
    timezone_name = payload.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise HistoricalWeatherError("Historical weather timezone is missing.")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HistoricalWeatherError("Historical weather timezone is invalid.") from exc

    records = payload.get("records")
    interval_days = (end_date - start_date).days + 1
    if not isinstance(records, list) or len(records) != interval_days:
        raise HistoricalWeatherError("Historical weather daily record count is incomplete.")
    expected_dates = [
        (start_date + timedelta(days=index)).isoformat()
        for index in range(interval_days)
    ]
    actual_dates = []
    usable_days = 0
    complete_days = 0
    for record in records:
        if not isinstance(record, dict):
            raise HistoricalWeatherError("Historical weather daily record is malformed.")
        record_date = record.get("date")
        if not isinstance(record_date, str):
            raise HistoricalWeatherError("Historical weather daily date is missing.")
        actual_dates.append(record_date)
        status = record.get("record_status")
        if status not in {"COMPLETE", "PARTIAL", "MISSING_DATE"}:
            raise HistoricalWeatherError("Historical weather record status is invalid.")

        values = {}
        for key, maximum in (
            ("precipitation_sum", 1000.0),
            ("et0_fao_evapotranspiration", 25.0),
        ):
            value = record.get(key)
            if value is None:
                values[key] = None
                continue
            if isinstance(value, bool):
                raise HistoricalWeatherError(f"Historical {key} must be numeric.")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise HistoricalWeatherError(f"Historical {key} is invalid.") from exc
            if not math.isfinite(number) or not 0 <= number <= maximum:
                raise HistoricalWeatherError(f"Historical {key} is outside its valid range.")
            values[key] = number
        if status == "MISSING_DATE" and any(value is not None for value in values.values()):
            raise HistoricalWeatherError("Missing historical dates cannot carry weather values.")
        if climate_units_present:
            for key, minimum, maximum in (
                ("relative_humidity_2m_min", 0.0, 100.0),
                ("wind_speed_10m_mean", 0.0, 100.0),
            ):
                climate_value = record.get(key)
                if climate_value is not None:
                    if isinstance(climate_value, bool):
                        raise HistoricalWeatherError(f"Historical {key} must be numeric.")
                    try:
                        climate_number = float(climate_value)
                    except (TypeError, ValueError) as exc:
                        raise HistoricalWeatherError(f"Historical {key} is invalid.") from exc
                    if not math.isfinite(climate_number) or not minimum <= climate_number <= maximum:
                        raise HistoricalWeatherError(f"Historical {key} is outside its valid range.")
                if status == "MISSING_DATE" and climate_value is not None:
                    raise HistoricalWeatherError("Missing historical dates cannot carry climate values.")
        if status == "COMPLETE":
            complete_days += 1
            if any(value is None for value in values.values()):
                raise HistoricalWeatherError("Complete historical records cannot omit precipitation or ET0.")
        if all(value is not None for value in values.values()):
            usable_days += 1

    if actual_dates != expected_dates:
        raise HistoricalWeatherError(
            "Historical weather dates are missing, duplicated, unordered or out of range."
        )
    return records, usable_days, complete_days


def _validate_historical_forecast_payload(
    payload: Any,
    start_date: date,
    end_date: date,
    latitude: float,
    longitude: float,
) -> tuple[list[dict], int, int]:
    """Validate the pinned IFS archive independently of ERA5 reanalysis."""
    if not isinstance(payload, dict):
        raise HistoricalForecastError("Historical forecast adapter returned a malformed result.")
    if (
        payload.get("source_id") != "open_meteo_ecmwf_ifs_historical_forecast"
        or payload.get("model_id") != "ecmwf_ifs"
        or payload.get("evidence_class") != "MODEL_ESTIMATE"
        or payload.get("data_kind") != "ARCHIVED_OPERATIONAL_FORECAST_MODEL_OUTPUT"
        or payload.get("raw_precipitation_is_effective_rainfall") is not False
        or payload.get("operational_recommendation_allowed") is not False
    ):
        raise HistoricalForecastError("Historical forecast source identity or evidence class is not qualified.")
    if payload.get("start_date") != start_date.isoformat() or payload.get("end_date") != end_date.isoformat():
        raise HistoricalForecastError("Historical forecast date window does not match the request.")
    try:
        returned_latitude = float(payload.get("requested_latitude"))
        returned_longitude = float(payload.get("requested_longitude"))
    except (TypeError, ValueError) as exc:
        raise HistoricalForecastError("Historical forecast requested coordinates are invalid.") from exc
    if (
        not math.isfinite(returned_latitude)
        or not math.isfinite(returned_longitude)
        or abs(returned_latitude - latitude) > 1e-6
        or abs(returned_longitude - longitude) > 1e-6
    ):
        raise HistoricalForecastError("Historical forecast coordinates do not match the farm.")
    timezone_name = payload.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise HistoricalForecastError("Historical forecast timezone is missing.")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HistoricalForecastError("Historical forecast timezone is invalid.") from exc
    units = payload.get("units")
    if not isinstance(units, dict):
        raise HistoricalForecastError("Historical forecast units are missing.")
    for variable, expected_unit in NORMALIZED_UNITS.items():
        if units.get(variable) != expected_unit:
            raise HistoricalForecastError(
                f"Historical forecast {variable} must use {expected_unit!r}."
            )

    records = payload.get("records")
    expected_dates = [
        (start_date + timedelta(days=index)).isoformat()
        for index in range((end_date - start_date).days + 1)
    ]
    if not isinstance(records, list) or len(records) != len(expected_dates):
        raise HistoricalForecastError("Historical forecast daily record count is incomplete.")
    actual_dates = []
    usable_days = 0
    complete_days = 0
    for record in records:
        if not isinstance(record, dict):
            raise HistoricalForecastError("Historical forecast daily record is malformed.")
        day_text = record.get("date")
        actual_dates.append(day_text)
        if record.get("record_status") not in {"COMPLETE", "PARTIAL", "MISSING_DATE"}:
            raise HistoricalForecastError("Historical forecast record status is invalid.")
        for variable, minimum, maximum in (
            ("precipitation_sum", 0.0, 1000.0),
            ("et0_fao_evapotranspiration", 0.0, 25.0),
        ):
            value = record.get(variable)
            if value is None:
                continue
            if isinstance(value, bool):
                raise HistoricalForecastError(f"Historical forecast {variable} must be numeric.")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise HistoricalForecastError(f"Historical forecast {variable} is invalid.") from exc
            if not math.isfinite(number) or not minimum <= number <= maximum:
                raise HistoricalForecastError(f"Historical forecast {variable} is outside its valid range.")
        if all(record.get(key) is not None for key in (
            "precipitation_sum", "et0_fao_evapotranspiration"
        )):
            usable_days += 1
        if record.get("record_status") == "COMPLETE":
            complete_days += 1
            if any(record.get(key) is None for key in (
                "precipitation_sum", "et0_fao_evapotranspiration"
            )):
                raise HistoricalForecastError("Complete historical forecast records cannot omit water-balance variables.")
    if actual_dates != expected_dates:
        raise HistoricalForecastError("Historical forecast dates are missing, duplicated, unordered or out of range.")
    return records, usable_days, complete_days


def collect_farm_evidence(
    farm: dict,
    assessment_date: date,
    forecast_days: int = 7,
    *,
    forecast_fetcher: Callable | None = None,
    stac_searcher: Callable | None = None,
    sentinel_processor: Callable | None = None,
    sentinel1_searcher: Callable | None = None,
    sentinel1_processor: Callable | None = None,
    wapor_client_factory: Callable | None = None,
    chirps_fetcher: Callable | None = None,
    soilgrids_fetcher: Callable | None = None,
    historical_weather_fetcher: Callable | None = None,
    historical_forecast_fetcher: Callable | None = None,
    nasa_power_fetcher: Callable | None = None,
    smap_fetcher: Callable | None = None,
    smap_daily_fetcher: Callable | None = None,
    gpm_imerg_fetcher: Callable | None = None,
    gpm_imerg_half_hourly_fetcher: Callable | None = None,
    gpm_imerg_early_fetcher: Callable | None = None,
    gpm_imerg_late_fetcher: Callable | None = None,
    copernicus_swi_fetcher: Callable | None = None,
    now: datetime | None = None,
) -> dict:
    """Fetch weather and satellite evidence independently for one saved farm.

    Existing farm coordinates are sufficient for point weather and CHIRPS
    rainfall extraction. A farmer-confirmed parcel polygon is required for
    parcel-level Sentinel-2 and WaPOR summaries. No parcel is fabricated.
    """
    if not isinstance(farm, dict):
        raise FarmEvidenceCollectionError("farm must be an object.")
    farm_id = farm.get("farm_id") or farm.get("id")
    if not isinstance(farm_id, str) or not farm_id.strip():
        raise FarmEvidenceCollectionError("farm_id is required.")
    latitude = _validate_coordinate(farm.get("latitude"), "latitude", -90, 90)
    longitude = _validate_coordinate(farm.get("longitude"), "longitude", -180, 180)
    requested_timezone = farm.get("timezone")
    if requested_timezone is not None:
        if not isinstance(requested_timezone, str) or not requested_timezone.strip():
            raise FarmEvidenceCollectionError("farm.timezone must be an IANA timezone when supplied.")
        try:
            ZoneInfo(requested_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise FarmEvidenceCollectionError("farm.timezone must be a valid IANA timezone.") from exc
    geometry = _validate_geometry(farm.get("geometry"))
    raw_planting_date = farm.get("planting_date_iso")
    if raw_planting_date is None:
        planting_date_iso = None
    elif isinstance(raw_planting_date, datetime):
        raise FarmEvidenceCollectionError(
            "farm.planting_date_iso must be a date, not a datetime."
        )
    elif isinstance(raw_planting_date, date):
        planting_date_iso = raw_planting_date.isoformat()
    elif isinstance(raw_planting_date, str):
        try:
            planting_date_iso = date.fromisoformat(raw_planting_date).isoformat()
        except ValueError as exc:
            raise FarmEvidenceCollectionError(
                "farm.planting_date_iso must use YYYY-MM-DD."
            ) from exc
    else:
        raise FarmEvidenceCollectionError(
            "farm.planting_date_iso must be an ISO date string when supplied."
        )
    if isinstance(forecast_days, bool) or not isinstance(forecast_days, int) or not 1 <= forecast_days <= 7:
        raise FarmEvidenceCollectionError("forecast_days must be an integer from 1 to 7.")
    if not isinstance(assessment_date, date) or isinstance(assessment_date, datetime):
        raise FarmEvidenceCollectionError("assessment_date must be a calendar date.")

    forecast_fetcher = forecast_fetcher or get_forecast
    stac_searcher = stac_searcher or search_items
    sentinel_processor = sentinel_processor or _default_sentinel_processor
    sentinel1_searcher = sentinel1_searcher or search_items
    sentinel1_processor = sentinel1_processor or _default_sentinel1_processor
    wapor_client_factory = wapor_client_factory or WaPORV3Client
    chirps_fetcher = chirps_fetcher or fetch_chirps_v3_geometry
    soilgrids_fetcher = soilgrids_fetcher or fetch_soilgrids_water_retention
    historical_weather_fetcher = historical_weather_fetcher or fetch_historical_weather
    historical_forecast_fetcher = historical_forecast_fetcher or fetch_historical_forecast
    nasa_power_fetcher = nasa_power_fetcher or fetch_nasa_power_daily
    smap_fetcher = smap_fetcher or fetch_smap_l4_harmony_subset
    smap_daily_fetcher = smap_daily_fetcher or fetch_nasa_power_smap_daily
    gpm_imerg_fetcher = gpm_imerg_fetcher or fetch_gpm_imerg_final_daily
    gpm_imerg_half_hourly_fetcher = (
        gpm_imerg_half_hourly_fetcher or fetch_gpm_imerg_final_half_hourly
    )
    gpm_imerg_early_fetcher = gpm_imerg_early_fetcher or (
        lambda lat, lon, target, *, max_lag_hours=0: fetch_gpm_imerg_half_hourly_run(
            lat, lon, target, run_type="EARLY", max_lag_hours=max_lag_hours
        )
    )
    gpm_imerg_late_fetcher = gpm_imerg_late_fetcher or (
        lambda lat, lon, target, *, max_lag_hours=0: fetch_gpm_imerg_half_hourly_run(
            lat, lon, target, run_type="LATE", max_lag_hours=max_lag_hours
        )
    )
    copernicus_swi_fetcher = copernicus_swi_fetcher or fetch_copernicus_swi_daily

    now = now or datetime.now(timezone.utc)
    if (
        not isinstance(now, datetime)
        or now.tzinfo is None
        or now.utcoffset() is None
    ):
        raise FarmEvidenceCollectionError("now must be a timezone-aware datetime.")
    now = now.astimezone(timezone.utc)
    collected_at = now.isoformat()
    sources: dict[str, dict] = {}
    resolved_timezone = requested_timezone
    timezone_source = "FARM_RECORD" if requested_timezone else "UNRESOLVED"

    # Weather uses the registered farm coordinate and is independent of
    # satellite geometry availability.
    try:
        weather = forecast_fetcher(latitude, longitude, days=forecast_days)
        if not isinstance(weather, dict):
            raise WeatherForecastError("Weather adapter returned a malformed result.")
        provider_timezone = weather.get("timezone")
        if resolved_timezone is None and isinstance(provider_timezone, str) and provider_timezone.strip():
            try:
                ZoneInfo(provider_timezone)
                resolved_timezone = provider_timezone
                timezone_source = "OPEN_METEO"
            except (ZoneInfoNotFoundError, ValueError):
                pass
        freshness = weather.get("freshness")
        weather_status = (
            "AVAILABLE" if freshness == "FRESH"
            else "STALE" if freshness == "STALE"
            else "QUALITY_UNKNOWN"
        )
        timezone_match = (
            provider_timezone == resolved_timezone
            if isinstance(provider_timezone, str) and resolved_timezone is not None
            else None
        )
        if timezone_match is False:
            weather_status = "QUALITY_CONFLICTED"
        sources["weather"] = {
            "provider": "Open-Meteo",
            "status": weather_status,
            "timezone_match": timezone_match,
            "evidence": weather,
            "raw_precipitation_is_effective_rainfall": False,
        }
    except Exception as exc:  # provider failures must not block other sources
        sources["weather"] = _source_failure("Open-Meteo", exc)

    # ERA5-Seamless supplies a recent daily reanalysis window. End the
    # request at least five UTC days before collection to respect the provider
    # publication delay. The data remains a model estimate, not a field station.
    if resolved_timezone is None:
        sources["historical_weather"] = {
            "provider": "Open-Meteo",
            "dataset": "ERA5-Seamless reanalysis",
            "status": "DEFERRED",
            "reason": "FARM_TIMEZONE_UNRESOLVED",
            "requested_window_days": HISTORICAL_WEATHER_WINDOW_DAYS,
        }
    else:
        historical_end_date = min(
            assessment_date - timedelta(days=HISTORICAL_WEATHER_PUBLICATION_LAG_DAYS),
            now.date() - timedelta(days=HISTORICAL_WEATHER_PUBLICATION_LAG_DAYS),
        )
        historical_start_date = historical_end_date - timedelta(
            days=HISTORICAL_WEATHER_WINDOW_DAYS - 1
        )
        historical_window_reason = "DEFAULT_RECENT_90_DAYS"
        selected_stage_windows = {}
        crop_code = farm.get("crop_code")
        if planting_date_iso and isinstance(crop_code, str) and crop_code.strip():
            try:
                phenology = resolve_crop_phenology(
                    crop_code,
                    planting_date_iso,
                    assessment_date,
                )
                if phenology.get("resolved_stage_code") in {"MID_SEASON", "LATE_SEASON"}:
                    windows_by_stage = phenology.get("stage_windows_by_code") or {}
                    for stage_code in ("MID_SEASON", "LATE_SEASON"):
                        candidate_window = windows_by_stage.get(stage_code) or {}
                        if (
                            candidate_window.get("status") in {"RESOLVED", "END_DATE_RANGE"}
                            and candidate_window.get("start_date")
                        ):
                            candidate_start = date.fromisoformat(candidate_window["start_date"])
                            if candidate_start <= historical_end_date:
                                selected_stage_windows[stage_code] = candidate_window

                # A supported annual-crop phenology cycle in progress needs
                # weather from planting, not merely from the current stage.
                # ERA5 publication lag remains in force, and the provider's
                # 366-day request limit is enforced without fabricating dates.
                if (
                    phenology.get("status") in {"STAGE_RESOLVED", "STAGE_AMBIGUOUS"}
                    and planting_date_iso <= historical_end_date.isoformat()
                ):
                    planting_day = date.fromisoformat(planting_date_iso)
                    requested_start = max(
                        planting_day,
                        historical_end_date - timedelta(days=365),
                    )
                    historical_start_date = requested_start
                    historical_window_reason = (
                        "PLANTING_TO_DATE"
                        if requested_start == planting_day
                        else "PLANTING_TO_DATE_CLAMPED_TO_366_DAYS"
                    )
                elif selected_stage_windows:
                    earliest_stage_start = min(
                        date.fromisoformat(item["start_date"])
                        for item in selected_stage_windows.values()
                    )
                    requested_start = max(
                        earliest_stage_start,
                        historical_end_date - timedelta(days=365),
                    )
                    historical_start_date = requested_start
                    historical_window_reason = (
                        "MID_AND_LATE_STAGE_TO_DATE"
                        if len(selected_stage_windows) == 2 and requested_start == earliest_stage_start
                        else "CURRENT_STAGE_TO_DATE"
                        if requested_start == earliest_stage_start
                        else "CURRENT_STAGE_WINDOWS_CLAMPED_TO_366_DAYS"
                    )
            except (CropPhenologyError, ValueError):
                # Reference phenology must never block independent weather/satellite collection.
                selected_stage_windows = {}
        historical_requested_days = (historical_end_date - historical_start_date).days + 1
        try:
            def _fetch_validated_era5_payload():
                payload = historical_weather_fetcher(
                    latitude,
                    longitude,
                    historical_start_date,
                    historical_end_date,
                    now=now,
                )
                _validate_historical_weather_payload(
                    payload,
                    historical_start_date,
                    historical_end_date,
                    latitude,
                    longitude,
                )
                return payload

            historical = cached_provider_call(
                "open_meteo_era5_seamless_historical",
                (
                    "ERA5_SEAMLESS_HISTORICAL_SCHEMA_1",
                    round(latitude, 5),
                    round(longitude, 5),
                    resolved_timezone,
                    historical_start_date.isoformat(),
                    historical_end_date.isoformat(),
                ),
                3 * 60 * 60,
                _fetch_validated_era5_payload,
            )
            records, usable_days, complete_days = _validate_historical_weather_payload(
                historical,
                historical_start_date,
                historical_end_date,
                latitude,
                longitude,
            )
            provider_timezone = historical.get("timezone")
            if provider_timezone != resolved_timezone:
                historical_status = "QUALITY_CONFLICTED"
                historical_reason = "FARM_AND_PROVIDER_TIMEZONES_DIFFER"
            elif usable_days == len(records) and complete_days == len(records):
                historical_status = "AVAILABLE"
                historical_reason = None
            elif usable_days > 0:
                historical_status = "PARTIAL"
                historical_reason = "SOME_DAILY_PRECIPITATION_OR_ET0_VALUES_MISSING"
            else:
                historical_status = "NO_VALID_DAILY_WATER_BALANCE_RECORDS"
                historical_reason = "NO_DAYS_WITH_BOTH_PRECIPITATION_AND_ET0"
            sources["historical_weather"] = {
                "provider": "Open-Meteo",
                "dataset": "ERA5-Seamless reanalysis",
                "status": historical_status,
                "reason": historical_reason,
                "evidence_class": "MODEL_ESTIMATE",
                "requested_window_days": historical_requested_days,
                "window_selection_reason": historical_window_reason,
                "stage_windows_context": selected_stage_windows,
                "daily_water_balance_usable_record_count": usable_days,
                "daily_complete_record_count": complete_days,
                "daily_record_count": len(records),
                "evidence": historical,
                "raw_precipitation_is_effective_rainfall": False,
                "et0_fao56_recalculation_is_independent_validation": False,
                "operational_recommendation_allowed": False,
            }
        except Exception as exc:
            sources["historical_weather"] = _source_failure(
                "Open-Meteo ERA5-Seamless historical reanalysis", exc
            )

    # Recent IFS archive is collected as an independent model product. It is
    # never appended to ERA5 or used to claim a current root-zone state.
    if resolved_timezone is None:
        sources["historical_forecast"] = {
            "provider": "Open-Meteo / ECMWF",
            "dataset": "ECMWF IFS Historical Forecast archive",
            "status": "DEFERRED",
            "reason": "FARM_TIMEZONE_UNRESOLVED",
            "operational_recommendation_allowed": False,
        }
    else:
        forecast_archive_end = min(assessment_date, now.date())
        forecast_archive_start = max(
            date(2022, 11, 7),
            forecast_archive_end - timedelta(days=30),
        )
        if forecast_archive_end < forecast_archive_start:
            sources["historical_forecast"] = {
                "provider": "Open-Meteo / ECMWF",
                "dataset": "ECMWF IFS Historical Forecast archive",
                "status": "OUTSIDE_TEMPORAL_COVERAGE",
                "available_from": "2022-11-07",
                "operational_recommendation_allowed": False,
            }
        else:
            try:
                def _fetch_validated_ifs_archive_payload():
                    payload = historical_forecast_fetcher(
                        latitude,
                        longitude,
                        forecast_archive_start,
                        forecast_archive_end,
                        now=now,
                    )
                    _validate_historical_forecast_payload(
                        payload,
                        forecast_archive_start,
                        forecast_archive_end,
                        latitude,
                        longitude,
                    )
                    return payload

                historical_forecast = cached_provider_call(
                    "open_meteo_ecmwf_ifs_historical_forecast",
                    (
                        "ECMWF_IFS_HISTORICAL_ARCHIVE_SCHEMA_1",
                        round(latitude, 5),
                        round(longitude, 5),
                        resolved_timezone,
                        forecast_archive_start.isoformat(),
                        forecast_archive_end.isoformat(),
                    ),
                    3 * 60 * 60,
                    _fetch_validated_ifs_archive_payload,
                )
                forecast_records, forecast_usable_days, forecast_complete_days = (
                    _validate_historical_forecast_payload(
                        historical_forecast,
                        forecast_archive_start,
                        forecast_archive_end,
                        latitude,
                        longitude,
                    )
                )
                forecast_timezone = historical_forecast.get("timezone")
                if forecast_timezone != resolved_timezone:
                    forecast_status = "QUALITY_CONFLICTED"
                    forecast_reason = "FARM_AND_PROVIDER_TIMEZONES_DIFFER"
                elif forecast_usable_days == len(forecast_records):
                    forecast_status = "AVAILABLE"
                    forecast_reason = None
                elif forecast_usable_days > 0:
                    forecast_status = "PARTIAL"
                    forecast_reason = "SOME_DAILY_PRECIPITATION_OR_ET0_VALUES_MISSING"
                else:
                    forecast_status = "NO_VALID_DAILY_WATER_BALANCE_RECORDS"
                    forecast_reason = "NO_DAYS_WITH_BOTH_PRECIPITATION_AND_ET0"

                forecast_source = {
                    "provider": "Open-Meteo / ECMWF",
                    "dataset": "Historical Forecast API",
                    "status": forecast_status,
                    "reason": forecast_reason,
                    "evidence_class": "MODEL_ESTIMATE",
                    "requested_window_days": len(forecast_records),
                    "daily_water_balance_usable_record_count": forecast_usable_days,
                    "daily_complete_record_count": forecast_complete_days,
                    "daily_record_count": len(forecast_records),
                    "evidence": historical_forecast,
                    "raw_precipitation_is_effective_rainfall": False,
                    "not_reanalysis": True,
                    "not_field_observation": True,
                    "operational_recommendation_allowed": False,
                }

                # Compare only dates available from both model products. The
                # report describes disagreement; it never averages or corrects.
                historical_source = sources.get("historical_weather", {})
                historical_evidence = (
                    historical_source.get("evidence")
                    if isinstance(historical_source, dict) else None
                )
                if (
                    isinstance(historical_evidence, dict)
                    and forecast_timezone == resolved_timezone
                    and historical_source.get("status") != "QUALITY_CONFLICTED"
                ):
                    try:
                        forecast_source["model_comparison_to_era5"] = (
                            compare_weather_products(
                                historical_forecast,
                                historical_evidence,
                            )
                        )
                    except WeatherComparisonError as exc:
                        forecast_source["model_comparison_status"] = "DEFERRED"
                        forecast_source["model_comparison_reason"] = (
                            "MODEL_COMPARISON_NOT_SAFE"
                        )
                        forecast_source["model_comparison_error_type"] = type(exc).__name__
                else:
                    forecast_source["model_comparison_status"] = (
                        "ERA5_OVERLAP_UNAVAILABLE_OR_TIMEZONE_CONFLICTED"
                    )

                # Expose which recent dates have independent model estimates,
                # without using them to extend the ERA5 soil-water replay.
                historical_end_text = (
                    historical_evidence.get("end_date")
                    if isinstance(historical_evidence, dict) else None
                )
                try:
                    historical_end = date.fromisoformat(historical_end_text)
                except (TypeError, ValueError):
                    historical_end = None
                if historical_end is not None and forecast_timezone == resolved_timezone:
                    recent_gap_dates = [
                        (historical_end + timedelta(days=offset)).isoformat()
                        for offset in range(1, (assessment_date - historical_end).days + 1)
                    ]
                    forecast_by_date = {
                        item["date"]: item for item in forecast_records
                    }
                    covered_gap_dates = [
                        day for day in recent_gap_dates
                        if day in forecast_by_date
                        and forecast_by_date[day].get("et0_fao_evapotranspiration") is not None
                        and forecast_by_date[day].get("precipitation_sum") is not None
                    ]
                    forecast_source["recent_reanalysis_gap_crosscheck"] = {
                        "gap_start_date": recent_gap_dates[0] if recent_gap_dates else None,
                        "gap_end_date": recent_gap_dates[-1] if recent_gap_dates else None,
                        "gap_day_count": len(recent_gap_dates),
                        "model_estimate_available_dates": covered_gap_dates,
                        "model_estimate_missing_dates": [
                            day for day in recent_gap_dates if day not in covered_gap_dates
                        ],
                        "status": (
                            "MODEL_ESTIMATES_AVAILABLE_NOT_ROOT_ZONE_STATE"
                            if covered_gap_dates else "NO_RECENT_GAP_COVERAGE"
                        ),
                        "soil_water_state_extended": False,
                        "operational_recommendation_allowed": False,
                    }
                sources["historical_forecast"] = forecast_source
            except Exception as exc:
                sources["historical_forecast"] = _source_failure(
                    "Open-Meteo ECMWF IFS Historical Forecast archive", exc
                )

    # NASA POWER is collected as a separate daily meteorology stream. It is
    # not substituted for Open-Meteo forecast/ERA5, and it does not supply ET0.
    # A short publication buffer avoids treating an unfinished current day as
    # a complete daily observation; records remain model/gridded estimates.
    nasa_power_end = min(assessment_date, now.date() - timedelta(days=2))
    nasa_power_start = nasa_power_end - timedelta(days=89)
    try:
        nasa_power = cached_provider_call(
            "nasa_power_daily",
            (round(latitude, 5), round(longitude, 5), nasa_power_start.isoformat(), nasa_power_end.isoformat()),
            6 * 60 * 60,
            lambda: nasa_power_fetcher(
                latitude, longitude, nasa_power_start, nasa_power_end
            ),
        )
        if not isinstance(nasa_power, dict):
            raise NasaPowerError("NASA POWER adapter returned a malformed payload.")
        if nasa_power.get("source_id") != "nasa_power_daily":
            raise NasaPowerError("NASA POWER source identity is unexpected.")
        if nasa_power.get("evidence_class") != "MODEL_ESTIMATE":
            raise NasaPowerError("NASA POWER evidence must remain MODEL_ESTIMATE.")
        if nasa_power.get("data_kind") != "NASA_POWER_GRIDDED_METEOROLOGY_NOT_FIELD_OBSERVATION":
            raise NasaPowerError("NASA POWER data kind is not correctly classified.")
        if nasa_power.get("time_standard") != "UTC":
            raise NasaPowerError("NASA POWER time standard must be UTC.")
        if (
            nasa_power.get("start_date") != nasa_power_start.isoformat()
            or nasa_power.get("end_date") != nasa_power_end.isoformat()
        ):
            raise NasaPowerError("NASA POWER returned a different date window.")
        try:
            returned_lat = float(nasa_power.get("requested_latitude"))
            returned_lon = float(nasa_power.get("requested_longitude"))
        except (TypeError, ValueError) as exc:
            raise NasaPowerError("NASA POWER coordinates are invalid.") from exc
        if (
            not math.isfinite(returned_lat) or not math.isfinite(returned_lon)
            or abs(returned_lat - latitude) > 1e-5
            or abs(returned_lon - longitude) > 1e-5
        ):
            raise NasaPowerError("NASA POWER coordinates do not match the farm.")
        records = nasa_power.get("records")
        expected_count = (nasa_power_end - nasa_power_start).days + 1
        if not isinstance(records, list) or len(records) != expected_count:
            raise NasaPowerError("NASA POWER daily coverage is incomplete.")
        expected_dates = [
            (nasa_power_start + timedelta(days=index)).isoformat()
            for index in range(expected_count)
        ]
        if [item.get("date") if isinstance(item, dict) else None for item in records] != expected_dates:
            raise NasaPowerError("NASA POWER daily dates are missing, duplicated or unordered.")
        complete_days = sum(
            item.get("record_status") == "COMPLETE" for item in records
        )
        sources["nasa_power"] = {
            "provider": "NASA POWER",
            "dataset": "Daily Point API",
            "status": "AVAILABLE" if complete_days == expected_count else "PARTIAL",
            "evidence_class": "MODEL_ESTIMATE",
            "requested_window_days": expected_count,
            "complete_day_count": complete_days,
            "daily_record_count": expected_count,
            "evidence": nasa_power,
            "cross_provider_substitution_performed": False,
            "provider_values_averaged": False,
            "raw_precipitation_is_effective_rainfall": False,
            "et0_provided": False,
            "operational_recommendation_allowed": False,
        }
    except Exception as exc:
        sources["nasa_power"] = _source_failure("NASA POWER Daily API", exc)

    # Retrieve only the local 9 km neighbourhood through NASA Harmony.
    # This avoids downloading the full global ~145 MB granule per farm.
    try:
        smap_cache_geometry = (
            json.dumps(geometry, sort_keys=True, separators=(",", ":"))
            if geometry is not None else None
        )
        def _fetch_smap():
            kwargs = {"as_of": now, "lookback_hours": 72}
            if geometry is not None:
                kwargs["geometry"] = geometry
            return smap_fetcher(latitude, longitude, **kwargs)
        smap = cached_provider_call(
            "nasa_smap_l4_smgp_v8_harmony_subset",
            (
                round(latitude, 5), round(longitude, 5),
                now.date().isoformat(), 72, smap_cache_geometry,
            ),
            3 * 60 * 60,
            _fetch_smap,
        )
        if not isinstance(smap, dict) or smap.get("source_id") != "nasa_smap_l4_smgp_v8_harmony_subset":
            raise SmapL4Error("NASA SMAP Harmony source identity is unexpected.")
        if smap.get("dataset_short_name") != "SPL4SMGP" or smap.get("dataset_version") != "8":
            raise SmapL4Error("NASA SMAP product/version is unexpected.")
        if smap.get("evidence_class") != "MODEL_ESTIMATE":
            raise SmapL4Error("NASA SMAP must remain classified as MODEL_ESTIMATE.")
        if smap.get("data_kind") != "ASSIMILATED_LAND_DATA_MODEL_SOIL_MOISTURE_NOT_FIELD_OBSERVATION":
            raise SmapL4Error("NASA SMAP data kind is not correctly classified.")
        if smap.get("nominal_spatial_resolution_m") != 9000 or smap.get("temporal_resolution_hours") != 3:
            raise SmapL4Error("NASA SMAP native resolution metadata is unexpected.")
        if smap.get("operational_recommendation_allowed") is not False:
            raise SmapL4Error("NASA SMAP evidence cannot directly authorize operational recommendations.")
        polygon_evidence = smap.get("polygon_evidence")
        if geometry is not None:
            if not isinstance(polygon_evidence, dict):
                raise SmapL4Error("NASA SMAP polygon evidence is missing for a farm with a boundary.")
            if polygon_evidence.get("spatial_method") != "CELL_CENTRE_IN_POLYGON_UNWEIGHTED":
                raise SmapL4Error("NASA SMAP polygon spatial method is unexpected.")
            if polygon_evidence.get("spatial_support_status") != "PARTIAL_SPATIAL_SUPPORT":
                raise SmapL4Error("NASA SMAP polygon support must remain explicitly partial.")
            if polygon_evidence.get("operational_recommendation_allowed") is not False:
                raise SmapL4Error("NASA SMAP polygon evidence cannot authorize operational recommendations.")
        evidence = smap.get("evidence")
        if not isinstance(evidence, dict):
            raise SmapL4Error("NASA SMAP geophysical evidence is missing.")
        for key in ("root_zone_soil_moisture_m3_m3", "surface_soil_moisture_m3_m3"):
            value = evidence.get(key)
            if (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(float(value)) or not 0 <= float(value) <= 1
            ):
                raise SmapL4Error(f"NASA SMAP {key} is missing or outside 0–1 m³/m³.")
        try:
            smap_lat = float(smap.get("requested_latitude"))
            smap_lon = float(smap.get("requested_longitude"))
        except (TypeError, ValueError) as exc:
            raise SmapL4Error("NASA SMAP requested coordinates are invalid.") from exc
        if abs(smap_lat - latitude) > 1e-6 or abs(smap_lon - longitude) > 1e-6:
            raise SmapL4Error("NASA SMAP requested coordinates do not match the farm.")
        sources["smap_l4_native_3hourly"] = {
            "provider": "NASA NSIDC DAAC / Harmony",
            "dataset": smap["dataset"],
            "status": "AVAILABLE_WITH_SPATIAL_AND_MODEL_LIMITATIONS",
            "evidence_class": "MODEL_ESTIMATE",
            "nominal_spatial_resolution_m": 9000,
            "temporal_resolution_hours": 3,
            "evidence": smap,
            "is_direct_root_zone_product": True,
            "root_zone_depth": "0-100 cm vertical average",
            "surface_depth": "0-5 cm vertical average",
            "farm_pixel_is_parcel_average": False,
            "polygon_evidence": polygon_evidence,
            "polygon_spatial_support_status": (
                polygon_evidence.get("spatial_support_status")
                if isinstance(polygon_evidence, dict) else "POINT_NEAREST_CELL_ONLY"
            ),
            "cross_provider_substitution_performed": False,
            "provider_values_averaged": False,
            "operational_recommendation_allowed": False,
        }
    except Exception as exc:
        failure = _source_failure("NASA NSIDC SMAP L4 Harmony subset", exc)
        if isinstance(exc, SmapL4Error) and "NASA_EARTHDATA_TOKEN_REQUIRED" in str(exc):
            failure["status"] = "AUTH_REQUIRED"
            failure["required_environment_variable"] = "ROOTPULSE_EARTHDATA_TOKEN"
            failure["setup"] = "Create a free NASA Earthdata Login account and access token; store it as a backend secret. The Harmony adapter subsets only the farm neighbourhood, not the full global file."
        elif isinstance(exc, SmapL4Error) and "TOKEN_REJECTED" in str(exc):
            failure["status"] = "AUTH_FAILED"
        sources["smap_l4_native_3hourly"] = failure

    # Public NASA POWER SMAP aliases expose daily UTC surface/root-zone
    # volumetric moisture derived from native SMAP L4 (~9 km) and regridded
    # to ~0.09 degrees. This route does not require Earthdata credentials.
    smap_daily_end = min(assessment_date, now.date() - timedelta(days=2))
    smap_daily_start = max(date(2015, 3, 31), smap_daily_end - timedelta(days=13))
    if smap_daily_end < date(2015, 3, 31):
        sources["smap_l4_daily"] = {
            "provider": "NASA POWER / SMAP L4",
            "status": "OUTSIDE_TEMPORAL_COVERAGE",
            "available_from": "2015-03-31",
        }
    else:
        try:
            smap_daily = cached_provider_call(
                "nasa_power_smap_l4_daily",
                (round(latitude, 5), round(longitude, 5), smap_daily_start.isoformat(), smap_daily_end.isoformat()),
                3 * 60 * 60,
                lambda: smap_daily_fetcher(
                    latitude, longitude, smap_daily_start, smap_daily_end
                ),
            )
            if not isinstance(smap_daily, dict) or smap_daily.get("source_id") != "nasa_power_smap_l4_daily":
                raise NasaPowerSmapError("NASA POWER SMAP source identity is unexpected.")
            if smap_daily.get("evidence_class") != "MODEL_ESTIMATE":
                raise NasaPowerSmapError("NASA POWER SMAP must remain MODEL_ESTIMATE.")
            if smap_daily.get("time_standard") != "UTC":
                raise NasaPowerSmapError("NASA POWER SMAP daily time standard must be UTC.")
            if smap_daily.get("credentials_required") is not False:
                raise NasaPowerSmapError("NASA POWER SMAP credential policy is unexpected.")
            if (
                smap_daily.get("start_date") != smap_daily_start.isoformat()
                or smap_daily.get("end_date") != smap_daily_end.isoformat()
            ):
                raise NasaPowerSmapError("NASA POWER SMAP returned a different date window.")
            records = smap_daily.get("records")
            expected_count = (smap_daily_end - smap_daily_start).days + 1
            expected_dates = [
                (smap_daily_start + timedelta(days=index)).isoformat()
                for index in range(expected_count)
            ]
            if not isinstance(records, list) or len(records) != expected_count:
                raise NasaPowerSmapError("NASA POWER SMAP daily coverage is incomplete.")
            if [item.get("date") if isinstance(item, dict) else None for item in records] != expected_dates:
                raise NasaPowerSmapError("NASA POWER SMAP daily dates are missing, duplicated or unordered.")
            complete_days = sum(
                item.get("RZMC") is not None and item.get("SFMC") is not None
                for item in records
            )
            sources["smap_l4_daily"] = {
                "provider": "NASA POWER / SMAP L4",
                "dataset": smap_daily["dataset"],
                "status": (
                    "NO_VALID_DATA" if complete_days == 0
                    else "AVAILABLE" if complete_days == expected_count
                    else "PARTIAL"
                ),
                "evidence_class": "MODEL_ESTIMATE",
                "complete_day_count": complete_days,
                "daily_record_count": expected_count,
                "native_source_grid": smap_daily["native_source_grid"],
                "delivery_grid": smap_daily["delivery_grid"],
                "root_zone_depth": smap_daily["root_zone_depth"],
                "surface_depth": smap_daily["surface_depth"],
                "evidence": smap_daily,
                "credentials_required": False,
                "cross_provider_substitution_performed": False,
                "provider_values_averaged": False,
                "do_not_merge_with_direct_nsidc_series": True,
                "operational_recommendation_allowed": False,
            }
        except Exception as exc:
            sources["smap_l4_daily"] = _source_failure("NASA POWER SMAP L4 Daily", exc)

    # Low-latency IMERG runs are independent estimates with different
    # processing cutoffs. Collect each separately; never blend or silently
    # replace Early with Late or Final.
    def _latest_utc_half_hour(cutoff):
        minute = 30 if cutoff.minute >= 30 else 0
        return cutoff.replace(minute=minute, second=0, microsecond=0)

    for run_name, run_fetcher, lag_hours, max_lag_hours, cache_ttl in (
        ("EARLY", gpm_imerg_early_fetcher, 5.5, 6.0, 15 * 60),
        ("LATE", gpm_imerg_late_fetcher, 15.5, 12.0, 60 * 60),
    ):
        source_key = f"gpm_imerg_{run_name.lower()}_half_hourly"
        target_start = _latest_utc_half_hour(now - timedelta(hours=lag_hours))
        expected_source_id = f"gpm_imerg_{run_name.lower()}_half_hourly_v07"
        try:
            run_payload = cached_provider_call(
                expected_source_id,
                (
                    round(latitude, 5), round(longitude, 5),
                    target_start.isoformat(), max_lag_hours,
                ),
                cache_ttl,
                lambda fetcher=run_fetcher, target=target_start, max_lag=max_lag_hours: fetcher(
                    latitude, longitude, target, max_lag_hours=max_lag
                ),
            )
            if (
                not isinstance(run_payload, dict)
                or run_payload.get("source_id") != expected_source_id
                or run_payload.get("run_type") != run_name
                or run_payload.get("version") != "07B"
            ):
                raise GpmImergHalfHourlyError(
                    f"IMERG {run_name} source identity, run or version is unexpected."
                )
            if run_payload.get("raw_precipitation_is_effective_rainfall") is not False:
                raise GpmImergHalfHourlyError("IMERG raw precipitation cannot be relabelled effective rainfall.")
            run_evidence = run_payload.get("evidence")
            if not isinstance(run_evidence, dict):
                raise GpmImergHalfHourlyError(f"IMERG {run_name} evidence is missing.")
            actual_start = run_evidence.get("time_start_utc")
            try:
                actual_start_dt = datetime.fromisoformat(actual_start.replace("Z", "+00:00"))
            except (AttributeError, ValueError) as exc:
                raise GpmImergHalfHourlyError(f"IMERG {run_name} interval timestamp is invalid.") from exc
            actual_start_dt = actual_start_dt.astimezone(timezone.utc)
            staleness_seconds = (target_start - actual_start_dt).total_seconds()
            if staleness_seconds < 0 or staleness_seconds > max_lag_hours * 3600:
                raise GpmImergHalfHourlyError(f"IMERG {run_name} returned an interval outside its permitted lag window.")
            rate = run_evidence.get("precipitation_rate_mm_hr")
            accumulation = run_evidence.get("precipitation_accumulation_mm_30min")
            if (
                isinstance(rate, bool) or not isinstance(rate, (int, float))
                or not math.isfinite(float(rate)) or not 0 <= float(rate) <= 1000
                or isinstance(accumulation, bool) or not isinstance(accumulation, (int, float))
                or not math.isfinite(float(accumulation))
                or abs(float(accumulation) - float(rate) * 0.5) > 1e-6
            ):
                raise GpmImergHalfHourlyError(f"IMERG {run_name} rate/accumulation is invalid or inconsistent.")
            sources[source_key] = {
                "provider": "NASA GES DISC / GPM",
                "dataset": run_payload["dataset"],
                "status": "AVAILABLE",
                "evidence_class": "SATELLITE_MULTI_SENSOR_ESTIMATE",
                "requested_interval_start_utc": target_start.isoformat().replace("+00:00", "Z"),
                "target_interval_start_utc": actual_start,
                "staleness_seconds": int(staleness_seconds),
                "maximum_permitted_lag_hours": max_lag_hours,
                "evidence": run_payload,
                "latency_class": f"NEAR_REAL_TIME_{run_name}",
                "nominal_publication_latency_hours": 4 if run_name == "EARLY" else 14,
                "raw_precipitation_is_effective_rainfall": False,
                "cross_provider_substitution_performed": False,
                "provider_values_averaged": False,
                "operational_recommendation_allowed": False,
            }
        except Exception as exc:
            failure = _source_failure(f"NASA GPM IMERG {run_name}", exc)
            if isinstance(exc, GpmImergHalfHourlyError) and "NASA_EARTHDATA_TOKEN_REQUIRED" in str(exc):
                failure["status"] = "AUTH_REQUIRED"
                failure["required_environment_variable"] = "ROOTPULSE_EARTHDATA_TOKEN"
            elif isinstance(exc, GpmImergHalfHourlyError) and "TOKEN_REJECTED" in str(exc):
                failure["status"] = "AUTH_FAILED"
            elif isinstance(exc, GpmImergHalfHourlyError) and "No accessible GPM_3IMERGHH" in str(exc):
                failure["status"] = "NO_VALID_DATA"
            sources[source_key] = failure

    # NASA GPM IMERG Final Daily is an independent satellite/gauge merged
    # rainfall context product. Its multi-month latency makes it historical
    # evidence only. Keep its daily mean rate separate from CHIRPS and from
    # effective rainfall.
    imerg_as_of = min(assessment_date, now.date())
    if imerg_as_of < date(1998, 1, 1) + timedelta(days=120):
        sources["gpm_imerg_final_daily"] = {
            "provider": "NASA GES DISC / GPM",
            "status": "OUTSIDE_TEMPORAL_COVERAGE",
            "available_from": "1998-01-01",
        }
    else:
        try:
            imerg = cached_provider_call(
                "gpm_imerg_final_daily_v07",
                (round(latitude, 5), round(longitude, 5), imerg_as_of.isoformat(), 730, 120),
                7 * 24 * 60 * 60,
                lambda: gpm_imerg_fetcher(
                    latitude, longitude, None, as_of=imerg_as_of, lookback_days=730
                ),
            )
            if not isinstance(imerg, dict) or imerg.get("source_id") != "gpm_imerg_final_daily_v07":
                raise GpmImergError("IMERG source identity is unexpected.")
            if imerg.get("run_type") != "FINAL" or imerg.get("version") != "07":
                raise GpmImergError("IMERG run/version is unexpected.")
            actual_imerg_date = imerg.get("target_date")
            try:
                actual_imerg_date_value = date.fromisoformat(actual_imerg_date)
            except (TypeError, ValueError) as exc:
                raise GpmImergError("IMERG returned an invalid daily date.") from exc
            if actual_imerg_date_value > imerg_as_of - timedelta(days=120):
                raise GpmImergError("IMERG Final daily granule is newer than the conservative publication cutoff.")
            imerg_target_date = actual_imerg_date_value
            if imerg.get("raw_precipitation_is_effective_rainfall") is not False:
                raise GpmImergError("IMERG raw precipitation cannot be relabelled effective rainfall.")
            evidence = imerg.get("evidence")
            if not isinstance(evidence, dict):
                raise GpmImergError("IMERG daily evidence is missing.")
            rate = evidence.get("precipitation_rate_mm_day")
            count = evidence.get("valid_half_hourly_sample_count")
            if (
                isinstance(rate, bool) or not isinstance(rate, (int, float))
                or not math.isfinite(float(rate)) or not 0 <= float(rate) <= 1000
                or isinstance(count, bool) or not isinstance(count, int)
                or not 0 <= count <= 48
            ):
                raise GpmImergError("IMERG daily precipitation rate or sample count is invalid.")
            sources["gpm_imerg_final_daily"] = {
                "provider": "NASA GES DISC / GPM",
                "dataset": imerg["dataset"],
                "status": "AVAILABLE",
                "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
                "target_date": imerg_target_date.isoformat(),
                "evidence": imerg,
                "cross_provider_substitution_performed": False,
                "provider_values_averaged": False,
                "raw_precipitation_is_effective_rainfall": False,
                "operational_recommendation_allowed": False,
            }
        except Exception as exc:
            failure = _source_failure("NASA GPM IMERG Final Daily", exc)
            if isinstance(exc, GpmImergError) and "NASA_EARTHDATA_TOKEN_REQUIRED" in str(exc):
                failure["status"] = "AUTH_REQUIRED"
                failure["required_environment_variable"] = "ROOTPULSE_EARTHDATA_TOKEN"
                failure["setup"] = "Create a free NASA Earthdata Login account and token; store it as a backend secret. Never put it in Android or source control."
            elif isinstance(exc, GpmImergError) and "TOKEN_REJECTED" in str(exc):
                failure["status"] = "AUTH_FAILED"
            sources["gpm_imerg_final_daily"] = failure

    # GPM IMERG Final Half-Hourly is retained as a separate interval
    # observation. Final has multi-month latency, so this collector requests
    # the latest conservative historical interval rather than pretending it
    # is a near-real-time alert feed.
    imerg_half_hourly_target_day = min(assessment_date, now.date()) - timedelta(days=120)
    imerg_half_hourly_start = datetime.combine(
        imerg_half_hourly_target_day, time(23, 30), tzinfo=timezone.utc
    )
    if imerg_half_hourly_target_day < date(2000, 6, 1):
        sources["gpm_imerg_final_half_hourly"] = {
            "provider": "NASA GES DISC / GPM",
            "status": "OUTSIDE_TEMPORAL_COVERAGE",
            "available_from": "2000-06-01",
        }
    else:
        try:
            imerg_half_hourly = cached_provider_call(
                "gpm_imerg_final_half_hourly_v07",
                (
                    round(latitude, 5), round(longitude, 5),
                    imerg_half_hourly_start.isoformat(),
                ),
                7 * 24 * 60 * 60,
                lambda: gpm_imerg_half_hourly_fetcher(
                    latitude, longitude, imerg_half_hourly_start
                ),
            )
            if (
                not isinstance(imerg_half_hourly, dict)
                or imerg_half_hourly.get("source_id") != "gpm_imerg_final_half_hourly_v07"
                or imerg_half_hourly.get("run_type") != "FINAL"
                or imerg_half_hourly.get("version") != "07B"
            ):
                raise GpmImergHalfHourlyError("IMERG half-hourly source identity/run/version is unexpected.")
            if imerg_half_hourly.get("raw_precipitation_is_effective_rainfall") is not False:
                raise GpmImergHalfHourlyError("IMERG raw precipitation cannot be relabelled effective rainfall.")
            evidence = imerg_half_hourly.get("evidence")
            if not isinstance(evidence, dict):
                raise GpmImergHalfHourlyError("IMERG half-hourly evidence is missing.")
            actual_start = evidence.get("time_start_utc")
            try:
                actual_start_dt = datetime.fromisoformat(actual_start.replace("Z", "+00:00"))
            except (AttributeError, ValueError) as exc:
                raise GpmImergHalfHourlyError("IMERG half-hourly interval timestamp is invalid.") from exc
            if actual_start_dt.astimezone(timezone.utc) != imerg_half_hourly_start:
                raise GpmImergHalfHourlyError("IMERG half-hourly returned a different UTC interval.")
            rate = evidence.get("precipitation_rate_mm_hr")
            accumulation = evidence.get("precipitation_accumulation_mm_30min")
            if (
                isinstance(rate, bool) or not isinstance(rate, (int, float))
                or not math.isfinite(float(rate)) or not 0 <= float(rate) <= 1000
                or isinstance(accumulation, bool) or not isinstance(accumulation, (int, float))
                or not math.isfinite(float(accumulation))
                or abs(float(accumulation) - float(rate) * 0.5) > 1e-6
            ):
                raise GpmImergHalfHourlyError("IMERG half-hourly rate/accumulation is invalid or inconsistent.")
            sources["gpm_imerg_final_half_hourly"] = {
                "provider": "NASA GES DISC / GPM",
                "dataset": imerg_half_hourly["dataset"],
                "status": "AVAILABLE",
                "evidence_class": "SATELLITE_GAUGE_MERGED_ESTIMATE",
                "target_interval_start_utc": actual_start,
                "evidence": imerg_half_hourly,
                "raw_precipitation_is_effective_rainfall": False,
                "cross_provider_substitution_performed": False,
                "provider_values_averaged": False,
                "operational_recommendation_allowed": False,
                "latency_class": "HISTORICAL_FINAL_PRODUCT",
            }
        except Exception as exc:
            failure = _source_failure("NASA GPM IMERG Final Half-Hourly", exc)
            if isinstance(exc, GpmImergHalfHourlyError) and "NASA_EARTHDATA_TOKEN_REQUIRED" in str(exc):
                failure["status"] = "AUTH_REQUIRED"
                failure["required_environment_variable"] = "ROOTPULSE_EARTHDATA_TOKEN"
            elif isinstance(exc, GpmImergHalfHourlyError) and "TOKEN_REJECTED" in str(exc):
                failure["status"] = "AUTH_FAILED"
            sources["gpm_imerg_final_half_hourly"] = failure

    # Copernicus CLMS SWI Global 1 km Daily V3 is a distinct soil-water
    # index with T-values describing temporal response, not soil depths.
    # Preserve all T-specific QFLAG bands and surface-state flag; never label
    # SWI as volumetric moisture or a direct root-zone measurement.
    swi_target_date = min(assessment_date, now.date()) - timedelta(days=2)
    if swi_target_date < date(2015, 1, 1):
        sources["copernicus_swi"] = {
            "provider": "Copernicus CLMS / JRC / EEA",
            "status": "OUTSIDE_TEMPORAL_COVERAGE",
            "available_from": "2015-01-01",
        }
    else:
        try:
            swi = cached_provider_call(
                "copernicus_clms_swi_global_1km_daily_v3",
                (round(latitude, 5), round(longitude, 5), swi_target_date.isoformat()),
                24 * 60 * 60,
                lambda: copernicus_swi_fetcher(
                    latitude, longitude, swi_target_date
                ),
            )
            if not isinstance(swi, dict) or swi.get("source_id") != "copernicus_clms_swi_global_1km_daily_v3":
                raise CopernicusSwiError("Copernicus SWI source identity is unexpected.")
            if swi.get("target_date") != swi_target_date.isoformat():
                raise CopernicusSwiError("Copernicus SWI returned a different date.")
            if swi.get("evidence_class") != "MODEL_DERIVED_SOIL_WATER_INDEX":
                raise CopernicusSwiError("Copernicus SWI evidence class is unexpected.")
            if swi.get("is_volumetric_soil_moisture") is not False:
                raise CopernicusSwiError("Copernicus SWI cannot be represented as volumetric moisture.")
            if swi.get("is_direct_root_zone_depth_measurement") is not False:
                raise CopernicusSwiError("Copernicus SWI cannot be represented as a direct root-zone measurement.")
            if swi.get("t_values_are_temporal_response_days_not_physical_depths") is not True:
                raise CopernicusSwiError("Copernicus SWI T-values must remain temporal response periods.")
            if swi.get("operational_recommendation_allowed") is not False:
                raise CopernicusSwiError("Copernicus SWI cannot directly authorize operational recommendations.")
            swi_values = swi.get("soil_water_index_percent_by_t_days")
            qflags = swi.get("quality_flag_percent_by_t_days_raw")
            if not isinstance(swi_values, dict) or not isinstance(qflags, dict):
                raise CopernicusSwiError("Copernicus SWI index or quality flags are missing.")
            if set(swi_values) != {"2", "5", "10", "15", "20", "40", "60", "100"}:
                raise CopernicusSwiError("Copernicus SWI T-value set is incomplete.")
            if set(qflags) != set(swi_values):
                raise CopernicusSwiError("Copernicus SWI quality flag T-value set does not match.")
            for key, value in swi_values.items():
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or not 0 <= float(value) <= 100
                ):
                    raise CopernicusSwiError(f"Copernicus SWI T={key} value is invalid.")
            for key, value in qflags.items():
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or not 0 <= float(value) <= 100
                ):
                    raise CopernicusSwiError(f"Copernicus SWI QFLAG T={key} value is invalid.")
            if not any(value is not None for value in swi_values.values()):
                raise CopernicusSwiError("Copernicus SWI has no valid index values.")
            sources["copernicus_swi"] = {
                "provider": "Copernicus CLMS / JRC / EEA",
                "dataset": swi["dataset"],
                "status": "AVAILABLE_WITH_INDEX_SEMANTIC_LIMITATIONS",
                "evidence_class": "MODEL_DERIVED_SOIL_WATER_INDEX",
                "target_date": swi_target_date.isoformat(),
                "nominal_spatial_resolution_m": 1000,
                "evidence": swi,
                "is_volumetric_soil_moisture": False,
                "is_direct_root_zone_measurement": False,
                "cross_provider_substitution_performed": False,
                "provider_values_averaged": False,
                "operational_recommendation_allowed": False,
            }
        except Exception as exc:
            failure = _source_failure("Copernicus CLMS SWI", exc)
            if isinstance(exc, CopernicusSwiError) and "COPERNICUS_CDSE_OAUTH_CREDENTIALS_REQUIRED" in str(exc):
                failure["status"] = "AUTH_REQUIRED"
                failure["required_environment_variables"] = [
                    "ROOTPULSE_CDSE_CLIENT_ID",
                    "ROOTPULSE_CDSE_CLIENT_SECRET",
                ]
                failure["setup"] = "Create a free Copernicus Data Space account and OAuth Client; store its client ID and secret as backend secrets. Never put them in Android or source control."
            elif isinstance(exc, CopernicusSwiError) and "CREDENTIALS_REJECTED" in str(exc):
                failure["status"] = "AUTH_FAILED"
            sources["copernicus_swi"] = failure

    # CHIRPS v3 final daily files are published monthly (not near-real-time).
    # A conservative 60-day lag avoids repeatedly requesting unpublished final
    # COGs. Daily values are pentad-constrained ERA5 disaggregations, not
    # independent daily station-blended observations. Use a point when no
    # farmer-confirmed parcel polygon exists; never invent a parcel boundary.
    chirps_end_date = assessment_date - timedelta(
        days=CHIRPS_FINAL_PUBLICATION_LAG_DAYS
    )
    chirps_start_date = chirps_end_date - timedelta(
        days=CHIRPS_MAX_DAYS_PER_REQUEST - 1
    )
    if chirps_end_date < CHIRPS_FINAL_START_DATE:
        sources["chirps_v3"] = {
            "provider": "Climate Hazards Center",
            "dataset": "CHIRPS v3 daily final",
            "status": "OUTSIDE_TEMPORAL_COVERAGE",
            "available_from": CHIRPS_FINAL_START_DATE.isoformat(),
            "requested_end_date": chirps_end_date.isoformat(),
        }
    else:
        chirps_start_date = max(chirps_start_date, CHIRPS_FINAL_START_DATE)
        rainfall_geometry = geometry or {
            "type": "Point",
            "coordinates": [longitude, latitude],
        }
        try:
            primary_error = None
            # Canonical JSON keeps the complete polygon identity hashable and
            # stable across calls; coordinates are not rounded or centroided.
            geometry_cache_identity = json.dumps(
                rainfall_geometry, sort_keys=True, separators=(",", ":")
            )

            def _fetch_validated_chirps_product(product):
                # Include full geometry and the exact CHIRPS v3 daily lineage
                # in the key. Cache only payloads that pass the date, product,
                # pixel-support and value validation below.
                payload = chirps_fetcher(
                    rainfall_geometry,
                    chirps_start_date,
                    chirps_end_date,
                    product,
                )
                _validate_chirps_daily_payload(
                    payload,
                    chirps_start_date,
                    chirps_end_date,
                    expected_product=product,
                )
                return payload

            try:
                rainfall = cached_provider_call(
                    "climate_hazards_chirps_v3_daily_final",
                    (
                        "CHIRPS_V3_DAILY_FINAL",
                        "rnl",
                        geometry_cache_identity,
                        chirps_start_date.isoformat(),
                        chirps_end_date.isoformat(),
                    ),
                    30 * 24 * 60 * 60,
                    lambda: _fetch_validated_chirps_product("rnl"),
                )
                records, valid_records = _validate_chirps_daily_payload(
                    rainfall, chirps_start_date, chirps_end_date, expected_product="rnl"
                )
                selected_product = "rnl"
            except Exception as exc:
                primary_error = exc
                if _is_chirps_transport_failure(exc):
                    raise
                # CHIRPS v3 SAT daily allocation is available from 1998.
                # It shares CHIRPS v3 pentadal totals with RNL but allocates
                # daily rainfall using IMERG Late rather than ERA5. Keep the
                # alternate lineage explicit and cache it under a distinct key.
                if chirps_start_date < date(1998, 1, 1):
                    raise
                rainfall = cached_provider_call(
                    "climate_hazards_chirps_v3_daily_final",
                    (
                        "CHIRPS_V3_DAILY_FINAL",
                        "sat",
                        geometry_cache_identity,
                        chirps_start_date.isoformat(),
                        chirps_end_date.isoformat(),
                    ),
                    30 * 24 * 60 * 60,
                    lambda: _fetch_validated_chirps_product("sat"),
                )
                records, valid_records = _validate_chirps_daily_payload(
                    rainfall, chirps_start_date, chirps_end_date, expected_product="sat"
                )
                selected_product = "sat"
            if len(valid_records) == len(records):
                chirps_status = "AVAILABLE"
            elif valid_records:
                chirps_status = "PARTIAL"
            else:
                chirps_status = "NO_VALID_PIXELS"
            sources["chirps_v3"] = {
                "provider": "Climate Hazards Center",
                "dataset": "CHIRPS v3 daily final",
                "status": chirps_status,
                "evidence_class": "SATELLITE_GAUGE_BLENDED_ESTIMATE",
                "geometry_type": rainfall_geometry.get("type"),
                "spatial_resolution": "0.05 degree",
                "requested_start_date": chirps_start_date.isoformat(),
                "requested_end_date": chirps_end_date.isoformat(),
                "publication_lag_days": CHIRPS_FINAL_PUBLICATION_LAG_DAYS,
                "selected_product": selected_product,
                "fallback": {
                    "attempted": selected_product == "sat",
                    "primary_product": "rnl",
                    "selected_product": selected_product,
                    "reason": (
                        type(primary_error).__name__ if selected_product == "sat"
                        else None
                    ),
                    "same_provider_product_fallback": True,
                    "provider_values_averaged": False,
                    "daily_allocation_is_identical": False,
                    "pentadal_total_family_is_shared": True,
                },
                "evidence": rainfall,
                "daily_interpretation": (
                    "Daily values are disaggregated from pentadal CHIRPS totals "
                    "using ERA5; they are not independent daily observations."
                ),
                "raw_precipitation_is_effective_rainfall": False,
                "cross_source_averaging_performed": False,
            }
        except Exception as exc:
            sources["chirps_v3"] = _source_failure(
                "Climate Hazards Center CHIRPS v3", exc
            )

    # Sentinel-2 scene discovery and processing are only parcel-specific when
    # an existing farmer-confirmed polygon is available.
    if geometry is None:
        sources["sentinel2"] = {
            "provider": "Copernicus Data Space Ecosystem",
            "status": "DEFERRED",
            "reason": "FARM_PLOT_POLYGON_NOT_AVAILABLE",
            "scene_discovery_performed": False,
            "parcel_summary_performed": False,
        }
    elif resolved_timezone is None:
        sources["sentinel2"] = {
            "provider": "Copernicus Data Space Ecosystem",
            "status": "DEFERRED",
            "reason": "FARM_TIMEZONE_UNRESOLVED",
            "scene_discovery_performed": False,
            "parcel_summary_performed": False,
        }
    else:
        local_zone = ZoneInfo(resolved_timezone)
        start = datetime.combine(
            assessment_date - timedelta(days=30), time.min, tzinfo=local_zone
        ).astimezone(timezone.utc)
        end = datetime.combine(
            assessment_date, time.max, tzinfo=local_zone
        ).astimezone(timezone.utc)
        try:
            stac_start = start.isoformat().replace("+00:00", "Z")
            stac_end = end.isoformat().replace("+00:00", "Z")
            catalogue = cached_provider_call(
                "copernicus_stac_sentinel2_l2a",
                (
                    json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                    stac_start,
                    stac_end,
                    "sentinel-2-l2a",
                    20,
                    80,
                ),
                6 * 60 * 60,
                lambda: stac_searcher(
                    geometry,
                    stac_start,
                    stac_end,
                    collection="sentinel-2-l2a",
                    limit=20,
                    cloud_cover_max=80,
                ),
            )
            items = catalogue.get("items", []) if isinstance(catalogue, dict) else []
            process_api_auth_requested = bool(
                os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
                or os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
                or os.getenv("CDSE_USERNAME", "").strip()
                or os.getenv("CDSE_PASSWORD", "")
            )
            if process_api_auth_requested:
                # The Process API needs only the catalogue scene identity and
                # acquisition time; it does not download the full SAFE assets.
                suitable = [
                    item for item in items
                    if isinstance(item.get("item_id"), str)
                    and isinstance(item.get("acquired_at"), str)
                ]
            else:
                suitable = [
                    item for item in items
                    if has_required_sentinel2_assets(item)
                ]
            suitable.sort(key=lambda item: item.get("acquired_at", ""), reverse=True)
            if not suitable:
                sources["sentinel2"] = {
                    "provider": "Copernicus Data Space Ecosystem",
                    "status": "NO_SUITABLE_SCENE",
                    "catalogue_items_found": len(items),
                    "processed_scene": None,
                    "catalogue": {
                        "collection": catalogue.get("collection"),
                        "query": catalogue.get("query"),
                    },
                }
            else:
                try:
                    processed = cached_provider_call(
                        "copernicus_sentinel2_l2a_polygon_processing_v2",
                        (
                            "SENTINEL2_PROCESS_API_SCHEMA_2",
                            suitable[0].get("item_id"),
                            suitable[0].get("acquired_at"),
                            json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                        ),
                        12 * 60 * 60,
                        lambda: sentinel_processor(suitable[0], geometry),
                    )
                    sources["sentinel2"] = {
                        "provider": "Copernicus Data Space Ecosystem",
                        "status": processed.get("status", "PROCESSING_COMPLETED"),
                        "catalogue_items_found": len(items),
                        "processed_scene": processed,
                        "scene_metadata": {
                            "item_id": suitable[0].get("item_id"),
                            "acquired_at": suitable[0].get("acquired_at"),
                            "cloud_cover_percent": suitable[0].get("cloud_cover_percent"),
                            "collection": suitable[0].get("collection"),
                        },
                    }
                except Exception as exc:
                    sources["sentinel2"] = {
                        **_source_failure("Copernicus Sentinel-2 processing", exc),
                        "catalogue_items_found": len(items),
                        "scene_metadata": {
                            "item_id": suitable[0].get("item_id"),
                            "acquired_at": suitable[0].get("acquired_at"),
                        },
                    }
        except Exception as exc:
            sources["sentinel2"] = _source_failure("Copernicus STAC", exc)

    # Sentinel-1 GRD is processed to terrain-corrected gamma0 only when
    # a confirmed parcel and machine OAuth credentials are available.
    if geometry is None:
        sources["sentinel1"] = {
            "provider": "Copernicus Data Space Sentinel Hub Process API",
            "status": "DEFERRED",
            "reason": "FARM_PLOT_POLYGON_NOT_AVAILABLE",
            "scene_discovery_performed": False,
            "parcel_processing_performed": False,
        }
    elif resolved_timezone is None:
        sources["sentinel1"] = {
            "provider": "Copernicus Data Space Sentinel Hub Process API",
            "status": "DEFERRED",
            "reason": "FARM_TIMEZONE_UNRESOLVED",
            "scene_discovery_performed": False,
            "parcel_processing_performed": False,
        }
    else:
        cdse_client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
        cdse_client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
        cdse_user_name = os.getenv("CDSE_USERNAME", "").strip()
        cdse_user_password = os.getenv("CDSE_PASSWORD", "")
        process_api_auth_requested = bool(
            cdse_client_id or cdse_client_secret or cdse_user_name or cdse_user_password
        )
        if not process_api_auth_requested:
            sources["sentinel1"] = {
                "provider": "Copernicus Data Space Sentinel Hub Process API",
                "status": "DEFERRED",
                "reason": "CDSE_MACHINE_CREDENTIALS_NOT_CONFIGURED",
                "scene_discovery_performed": False,
                "parcel_processing_performed": False,
            }
        elif (
            (cdse_client_id or cdse_client_secret)
            and not (cdse_client_id and cdse_client_secret)
        ) or (
            not (cdse_client_id or cdse_client_secret)
            and (cdse_user_name or cdse_user_password)
            and not (cdse_user_name and cdse_user_password)
        ):
            sources["sentinel1"] = {
                "provider": "Copernicus Data Space Sentinel Hub Process API",
                "status": "CONFIGURATION_ERROR",
                "reason": "CDSE_CREDENTIAL_PAIR_INCOMPLETE",
                "scene_discovery_performed": False,
                "parcel_processing_performed": False,
            }
        else:
            local_zone = ZoneInfo(resolved_timezone)
            s1_start = datetime.combine(
                assessment_date - timedelta(days=30),
                time.min,
                tzinfo=local_zone,
            ).astimezone(timezone.utc)
            s1_end = datetime.combine(
                assessment_date,
                time.max,
                tzinfo=local_zone,
            ).astimezone(timezone.utc)
            s1_start_text = s1_start.isoformat().replace("+00:00", "Z")
            s1_end_text = s1_end.isoformat().replace("+00:00", "Z")
            try:
                catalogue = cached_provider_call(
                    "copernicus_stac_sentinel1_grd",
                    (
                        json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                        s1_start_text,
                        s1_end_text,
                        "sentinel-1-grd",
                        20,
                    ),
                    6 * 60 * 60,
                    lambda: sentinel1_searcher(
                        geometry,
                        s1_start_text,
                        s1_end_text,
                        collection="sentinel-1-grd",
                        limit=20,
                    ),
                )
                s1_items = catalogue.get("items", []) if isinstance(catalogue, dict) else []
                s1_suitable = [
                    item for item in s1_items
                    if "IW" in str(item.get("item_id", "")).upper()
                    and "DV" in str(item.get("item_id", "")).upper()
                    and isinstance(item.get("acquired_at"), str)
                ]
                s1_suitable.sort(
                    key=lambda item: item.get("acquired_at", ""),
                    reverse=True,
                )
                if not s1_suitable:
                    sources["sentinel1"] = {
                        "provider": "Copernicus Data Space Sentinel Hub Process API",
                        "status": "NO_SUITABLE_SCENE",
                        "catalogue_items_found": len(s1_items),
                        "processed_scene": None,
                        "processing_level": "GAMMA0_TERRAIN",
                    }
                else:
                    selected_s1 = s1_suitable[0]
                    processed_s1 = cached_provider_call(
                        "copernicus_sentinel1_grd_polygon_processing_v1",
                        (
                            "SENTINEL1_GAMMA0_TERRAIN_SCHEMA_1",
                            selected_s1.get("item_id"),
                            selected_s1.get("acquired_at"),
                            json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                            "COPERNICUS_30",
                            "LEE_3x3",
                            20,
                        ),
                        12 * 60 * 60,
                        lambda: sentinel1_processor(selected_s1, geometry),
                    )
                    sources["sentinel1"] = {
                        "provider": "Copernicus Data Space Sentinel Hub Process API",
                        "status": processed_s1.get("status", "PROCESSING_COMPLETED"),
                        "catalogue_items_found": len(s1_items),
                        "processed_scene": processed_s1,
                        "scene_metadata": {
                            "item_id": selected_s1.get("item_id"),
                            "acquired_at": selected_s1.get("acquired_at"),
                            "collection": selected_s1.get("collection"),
                        },
                        "scientific_interpretation": (
                            "Terrain-corrected gamma0 backscatter is influenced by surface moisture, "
                            "vegetation, roughness and acquisition geometry; it is not direct volumetric "
                            "or root-zone soil moisture."
                        ),
                    }
            except Exception as exc:
                sources["sentinel1"] = _source_failure(
                    "Copernicus Sentinel-1 GRD processing", exc
                )

    # SoilGrids water-retention predictions are static soil priors. A saved
    # plot polygon is used when available; otherwise sample the existing farm
    # coordinate. The adapter retains 90% quantiles and native depth layers.
    soil_geometry = geometry or {
        "type": "Point",
        "coordinates": [longitude, latitude],
    }
    try:
        def _fetch_validated_soilgrids_payload():
            evidence = soilgrids_fetcher(soil_geometry)
            if not isinstance(evidence, dict):
                raise SoilGridsWcsError("SoilGrids adapter returned a malformed result.")
            if evidence.get("source_id") != "isric_soilgrids_v2_wcs_water_retention":
                raise SoilGridsWcsError("SoilGrids source identity is unexpected.")
            if evidence.get("evidence_class") != "MODEL_ESTIMATE":
                raise SoilGridsWcsError("SoilGrids evidence must remain MODEL_ESTIMATE.")
            if evidence.get("geometry_type") != soil_geometry.get("type"):
                raise SoilGridsWcsError("SoilGrids geometry identity does not match the request.")
            successful_count = evidence.get("successful_coverage_count")
            expected_count = evidence.get("expected_coverage_count")
            if (
                isinstance(successful_count, bool) or not isinstance(successful_count, int)
                or isinstance(expected_count, bool) or not isinstance(expected_count, int)
                or expected_count <= 0 or not 0 <= successful_count <= expected_count
            ):
                raise SoilGridsWcsError("SoilGrids coverage counts are invalid.")
            conflicts = evidence.get("quality_conflict_coverage_count", 0)
            if (
                isinstance(conflicts, bool) or not isinstance(conflicts, int)
                or conflicts < 0 or conflicts > expected_count - successful_count
            ):
                raise SoilGridsWcsError("SoilGrids quality-conflict count is invalid.")
            consistency_payload = evidence.get("hydraulic_consistency_by_depth")
            if not isinstance(consistency_payload, dict):
                raise SoilGridsWcsError("SoilGrids hydraulic consistency payload is malformed.")
            return evidence

        soil_cache_geometry = json.dumps(
            soil_geometry, sort_keys=True, separators=(",", ":")
        )
        soil_evidence = cached_provider_call(
            "isric_soilgrids_v2_wcs_water_retention",
            ("SOILGRIDS_WCS_WATER_RETENTION_SCHEMA_2", soil_cache_geometry),
            30 * 24 * 60 * 60,
            _fetch_validated_soilgrids_payload,
        )
        if not isinstance(soil_evidence, dict):
            raise SoilGridsWcsError("SoilGrids cache returned a malformed result.")
        successful = soil_evidence.get("successful_coverage_count")
        expected = soil_evidence.get("expected_coverage_count")
        if (
            isinstance(successful, bool) or not isinstance(successful, int)
            or isinstance(expected, bool) or not isinstance(expected, int)
            or expected <= 0 or not 0 <= successful <= expected
        ):
            raise SoilGridsWcsError("SoilGrids coverage counts are invalid.")
        quality_conflicts = soil_evidence.get("quality_conflict_coverage_count", 0)
        if (
            isinstance(quality_conflicts, bool)
            or not isinstance(quality_conflicts, int)
            or quality_conflicts < 0
            or quality_conflicts > expected - successful
        ):
            raise SoilGridsWcsError("SoilGrids quality-conflict count is invalid.")
        consistency = soil_evidence.get("hydraulic_consistency_by_depth", {})
        consistency_statuses = [
            item.get("status") for item in consistency.values()
            if isinstance(item, dict)
        ] if isinstance(consistency, dict) else []
        if quality_conflicts > 0 or "PHYSICALLY_INCONSISTENT" in consistency_statuses:
            soil_status = "QUALITY_CONFLICTED"
        elif (
            successful == expected
            and len(consistency_statuses) == 6
            and all(
                value == "CONSISTENT_WV0033_ABOVE_WV1500"
                for value in consistency_statuses
            )
        ):
            soil_status = "AVAILABLE"
        else:
            soil_status = "PARTIAL"
        sources["soilgrids"] = {
            "provider": "ISRIC World Soil Information",
            "status": soil_status,
            "evidence": soil_evidence,
            "evidence_class": "MODEL_ESTIMATE",
            "operational_recommendation_allowed": False,
        }
    except Exception as exc:
        sources["soilgrids"] = _source_failure(
            "ISRIC SoilGrids WCS", exc
        )

    # WaPOR catalogue discovery is safe without a plot. Polygon raster
    # statistics require both a confirmed polygon and an explicit mapset
    # selection so the service cannot choose an agronomically unrelated layer.
    try:
        wapor = wapor_client_factory()
        mapsets = cached_provider_call(
            "fao_wapor_v3_mapset_catalogue",
            ("WAPOR_V3_MAPSETS",),
            24 * 60 * 60,
            wapor.list_mapsets,
        )
        configured_mapset = os.getenv("ROOTPULSE_WAPOR_MAPSET_CODE", "").strip()
        configured_raster = os.getenv("ROOTPULSE_WAPOR_RASTER_CODE", "").strip() or None
        if not configured_mapset:
            sources["wapor"] = {
                "provider": "FAO",
                "dataset": "WaPOR v3",
                "status": "CATALOGUE_AVAILABLE_SELECTION_REQUIRED",
                "mapsets": mapsets,
                "polygon_summary": None,
                "reason": "EXPLICIT_MAPSET_SELECTION_REQUIRED",
            }
        elif geometry is None:
            sources["wapor"] = {
                "provider": "FAO",
                "dataset": "WaPOR v3",
                "status": "DEFERRED",
                "mapsets": mapsets,
                "reason": "FARM_PLOT_POLYGON_NOT_AVAILABLE",
            }
        else:
            raster_selection_key = configured_raster or "LATEST_AVAILABLE_AT_OR_BEFORE_ASSESSMENT_DATE"
            summary = cached_provider_call(
                "fao_wapor_v3_polygon_summary_v2",
                (
                    "WAPOR_V3_POLYGON_SUMMARY_SCHEMA_3",
                    configured_mapset,
                    raster_selection_key,
                    assessment_date.isoformat(),
                    json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                ),
                6 * 60 * 60,
                lambda: wapor.summarize_polygon(
                    configured_mapset,
                    geometry,
                    raster_code=configured_raster,
                    as_of_date=assessment_date,
                ),
            )
            sources["wapor"] = {
                "provider": "FAO",
                "dataset": "WaPOR v3",
                "status": "AVAILABLE",
                "mapsets": mapsets,
                "raster_selection": raster_selection_key,
                "polygon_summary": summary,
            }

        additional_products = {}
        if geometry is None:
            additional_products = {
                "aeti": {"status": "DEFERRED", "reason": "FARM_PLOT_POLYGON_NOT_AVAILABLE"},
                "gbwp": {"status": "DEFERRED", "reason": "FARM_PLOT_POLYGON_NOT_AVAILABLE"},
            }
        else:
            available_codes = {
                item.get("code") for item in mapsets
                if isinstance(item, dict) and isinstance(item.get("code"), str)
            }
            specs = {
                "aeti": ("AETI", {"D"}),
                "gbwp": ("GBWP", {"S", "Y"}),
            }
            for product_name, (variable, suffixes) in specs.items():
                candidates = [
                    code for code in available_codes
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
                selected_mapset = candidates[0] if candidates else None
                if selected_mapset is None:
                    additional_products[product_name] = {
                        "status": "MAPSET_NOT_LISTED",
                        "reason": "NO_SUPPORTED_PRODUCT_MAPSET_IN_LIVE_CATALOGUE",
                    }
                    continue
                try:
                    product_summary = cached_provider_call(
                        "fao_wapor_v3_context_product_polygon_summary_v1",
                        (
                            "WAPOR_V3_CONTEXT_PRODUCT_SCHEMA_1",
                            product_name,
                            selected_mapset,
                            assessment_date.isoformat(),
                            json.dumps(geometry, sort_keys=True, separators=(",", ":")),
                        ),
                        6 * 60 * 60,
                        lambda selected=selected_mapset: wapor.summarize_polygon(
                            selected, geometry, as_of_date=assessment_date
                        ),
                    )
                    additional_products[product_name] = {
                        "status": "AVAILABLE",
                        "mapset_code": selected_mapset,
                        "polygon_summary": product_summary,
                    }
                except Exception as product_exc:
                    additional_products[product_name] = {
                        "status": "UNAVAILABLE",
                        "mapset_code": selected_mapset,
                        "reason": type(product_exc).__name__,
                    }
        if isinstance(sources.get("wapor"), dict):
            sources["wapor"]["additional_products"] = additional_products
    except Exception as exc:
        sources["wapor"] = _source_failure("FAO WaPOR v3", exc)

    return {
        "farm_id": farm_id.strip(),
        "crop_code": farm.get("crop_code"),
        "assessment_date": assessment_date.isoformat(),
        "farm_context": {
            "latitude": latitude,
            "longitude": longitude,
            "timezone": resolved_timezone,
            "timezone_source": timezone_source,
            "planting_date_iso": planting_date_iso,
            "parcel_geometry_available": geometry is not None,
        },
        "collected_at_utc": collected_at,
        "sources": sources,
        "cross_source_policy": {
            "provider_values_averaged": False,
            "raw_precipitation_is_effective_rainfall": False,
            "rainfall_sources_averaged": False,
            "chirps_v3_final_is_near_real_time": False,
            "historical_raw_precipitation_is_effective_rainfall": False,
            "historical_et0_recalculation_is_independent_validation": False,
            "historical_forecast_merged_with_era5": False,
            "historical_forecast_used_to_extend_root_zone_state": False,
            "weather_model_disagreement_is_validation_or_bias_correction": False,
            "soilgrids_is_field_measured": False,
            "soilgrids_water_retention_quantiles_averaged": False,
            "satellite_indices_are_root_zone_moisture": False,
            "missing_provider_blocks_other_sources": False,
        },
        "operational_recommendation_allowed": False,
        "scientific_boundary": (
            "This endpoint collects evidence only. It does not calculate a "
            "root-zone water balance or issue irrigation instructions. "
            "Satellite indicators are not direct root-zone moisture measurements."
        ),
    }
