"""Automatic, provenance-preserving farm evidence collection.

This orchestration layer fetches provider evidence for an already registered
farm. It never invents a parcel boundary, silently averages providers, or
turns satellite indicators into root-zone moisture or irrigation instructions.
"""
from __future__ import annotations

import math
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from shapely.geometry import shape

from weather_forecast import WeatherForecastError, get_forecast
from historical_weather import HistoricalWeatherError, fetch_historical_weather
from chirps_v3_remote import ChirpsV3RemoteError, fetch_daily_geometry as fetch_chirps_v3_geometry
from soilgrids_wcs import SoilGridsWcsError, fetch_soilgrids_water_retention
from copernicus_stac import CopernicusStacError, search_items
from sentinel2_pipeline import (
    Sentinel2ProcessingError,
    has_required_sentinel2_assets,
    process_sentinel2_item,
)
from wapor_v3_client import WaPORClientError, WaPORV3Client


CHIRPS_FINAL_PUBLICATION_LAG_DAYS = 60
CHIRPS_MAX_DAYS_PER_REQUEST = 31
CHIRPS_FINAL_START_DATE = date(1981, 1, 1)
HISTORICAL_WEATHER_WINDOW_DAYS = 90
HISTORICAL_WEATHER_PUBLICATION_LAG_DAYS = 5


class FarmEvidenceCollectionError(ValueError):
    """Raised when the farm context itself is invalid."""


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
    # Keep provider errors isolated and avoid returning credentials, URLs or
    # response bodies that may contain sensitive operational details.
    return {
        "provider": provider,
        "status": "UNAVAILABLE",
        "error_type": type(exc).__name__,
        "detail": str(exc)[:240],
    }


def _validate_chirps_daily_payload(payload, start_date, end_date):
    """Validate source identity, daily coverage, pixel support and values."""
    if not isinstance(payload, dict):
        raise ChirpsV3RemoteError("CHIRPS adapter returned a malformed payload.")
    if payload.get("dataset_version") != "3.0" or payload.get("product") != "rnl":
        raise ChirpsV3RemoteError("CHIRPS dataset version or daily product is unexpected.")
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


def collect_farm_evidence(
    farm: dict,
    assessment_date: date,
    forecast_days: int = 7,
    *,
    forecast_fetcher: Callable | None = None,
    stac_searcher: Callable | None = None,
    sentinel_processor: Callable | None = None,
    wapor_client_factory: Callable | None = None,
    chirps_fetcher: Callable | None = None,
    soilgrids_fetcher: Callable | None = None,
    historical_weather_fetcher: Callable | None = None,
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
    sentinel_processor = sentinel_processor or process_sentinel2_item
    wapor_client_factory = wapor_client_factory or WaPORV3Client
    chirps_fetcher = chirps_fetcher or fetch_chirps_v3_geometry
    soilgrids_fetcher = soilgrids_fetcher or fetch_soilgrids_water_retention
    historical_weather_fetcher = historical_weather_fetcher or fetch_historical_weather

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
        try:
            historical = historical_weather_fetcher(
                latitude,
                longitude,
                historical_start_date,
                historical_end_date,
                now=now,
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
                "requested_window_days": HISTORICAL_WEATHER_WINDOW_DAYS,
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
            rainfall = chirps_fetcher(
                rainfall_geometry,
                chirps_start_date,
                chirps_end_date,
                "rnl",
            )
            records, valid_records = _validate_chirps_daily_payload(
                rainfall, chirps_start_date, chirps_end_date
            )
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
            catalogue = stac_searcher(
                geometry,
                start.isoformat().replace("+00:00", "Z"),
                end.isoformat().replace("+00:00", "Z"),
                collection="sentinel-2-l2a",
                limit=20,
                cloud_cover_max=80,
            )
            items = catalogue.get("items", []) if isinstance(catalogue, dict) else []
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
                    processed = sentinel_processor(suitable[0], geometry)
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

    # SoilGrids water-retention predictions are static soil priors. A saved
    # plot polygon is used when available; otherwise sample the existing farm
    # coordinate. The adapter retains 90% quantiles and native depth layers.
    soil_geometry = geometry or {
        "type": "Point",
        "coordinates": [longitude, latitude],
    }
    try:
        soil_evidence = soilgrids_fetcher(soil_geometry)
        if not isinstance(soil_evidence, dict):
            raise SoilGridsWcsError("SoilGrids adapter returned a malformed result.")
        successful = soil_evidence.get("successful_coverage_count")
        expected = soil_evidence.get("expected_coverage_count")
        if (
            isinstance(successful, bool) or not isinstance(successful, int)
            or isinstance(expected, bool) or not isinstance(expected, int)
            or expected <= 0 or not 0 <= successful <= expected
        ):
            raise SoilGridsWcsError("SoilGrids coverage counts are invalid.")
        consistency = soil_evidence.get("hydraulic_consistency_by_depth", {})
        consistency_statuses = [
            item.get("status") for item in consistency.values()
            if isinstance(item, dict)
        ] if isinstance(consistency, dict) else []
        if "PHYSICALLY_INCONSISTENT" in consistency_statuses:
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

    # WaPOR RSM is acquired automatically from the saved farm location.
    # Prefer the national 100 m product when a valid pixel exists; otherwise
    # fall back to the global 300 m product. A point sample remains location
    # context, never a parcel mean or direct root-zone measurement.
    try:
        wapor = wapor_client_factory()
        mapsets = wapor.list_mapsets()
        available_mapsets = {
            item.get("code")
            for item in mapsets
            if isinstance(item, dict) and isinstance(item.get("code"), str)
        }
        configured_mapset = os.getenv("ROOTPULSE_WAPOR_MAPSET_CODE", "").strip()
        configured_raster = os.getenv("ROOTPULSE_WAPOR_RASTER_CODE", "").strip()

        if configured_mapset:
            candidates = [configured_mapset]
        else:
            candidates = ["L2-RSM-D", "L1-RSM-D"]

        if configured_mapset and configured_mapset not in available_mapsets:
            raise WaPORClientError(
                "Configured WaPOR mapset is not present in the live catalogue."
            )

        wapor_evidence = None
        wapor_status = None
        wapor_selection_reason = None
        candidate_failures = []

        for mapset_code in candidates:
            if mapset_code not in available_mapsets:
                candidate_failures.append({
                    "mapset_code": mapset_code,
                    "reason": "MAPSET_NOT_LISTED_BY_PROVIDER",
                })
                continue

            # Use an existing confirmed plot polygon for spatial statistics
            # when it is available; otherwise sample the saved farm point.
            if geometry is not None:
                try:
                    polygon_summary = wapor.summarize_polygon(
                        mapset_code,
                        geometry,
                        raster_code=(
                            configured_raster
                            if configured_mapset else None
                        ),
                    )
                    if polygon_summary.get("quality_status") == "SPATIAL_SUPPORT_AVAILABLE":
                        wapor_evidence = polygon_summary
                        wapor_status = "AVAILABLE"
                        break
                    candidate_failures.append({
                        "mapset_code": mapset_code,
                        "reason": "POLYGON_SPATIAL_SUPPORT_INSUFFICIENT",
                        "quality_status": polygon_summary.get("quality_status"),
                    })
                except WaPORClientError as exc:
                    candidate_failures.append({
                        "mapset_code": mapset_code,
                        "reason": str(exc)[:200],
                    })

            try:
                point_evidence = wapor.sample_point(
                    mapset_code,
                    {
                        "type": "Point",
                        "coordinates": [longitude, latitude],
                    },
                    raster_code=configured_raster or None,
                )
                if (
                    point_evidence.get("variable") != "RSM"
                    or point_evidence.get("unit") != "%"
                    or point_evidence.get("measure_caption") != "Relative Soil Moisture"
                    or point_evidence.get("not_direct_root_zone_measurement") is not True
                    or point_evidence.get("operational_recommendation_allowed") is not False
                ):
                    raise WaPORClientError(
                        "WaPOR point evidence does not match the relative-soil-moisture contract."
                    )
                relative_value = point_evidence.get("value")
                if (
                    isinstance(relative_value, bool)
                    or not isinstance(relative_value, (int, float))
                    or not math.isfinite(float(relative_value))
                    or not 0 <= float(relative_value) <= 100
                ):
                    raise WaPORClientError(
                        "WaPOR relative soil-moisture value is outside 0..100 percent."
                    )
                wapor_evidence = point_evidence
                wapor_status = "POINT_CONTEXT_AVAILABLE"
                wapor_selection_reason = (
                    "NATIONAL_100M_PREFERRED_GLOBAL_300M_FALLBACK"
                    if not configured_mapset else "EXPLICIT_MAPSET_CONFIGURATION"
                )
                break
            except WaPORClientError as exc:
                candidate_failures.append({
                    "mapset_code": mapset_code,
                    "reason": str(exc)[:200],
                })

        if wapor_evidence is not None:
            sources["wapor"] = {
                "provider": "FAO",
                "dataset": "WaPOR v3",
                "status": wapor_status,
                "selected_mapset_code": wapor_evidence.get("mapset_code"),
                "selection_policy": wapor_selection_reason,
                "mapsets": mapsets,
                "evidence": wapor_evidence,
                "polygon_summary": (
                    wapor_evidence if wapor_status == "AVAILABLE" else None
                ),
                "point_context_only": wapor_status == "POINT_CONTEXT_AVAILABLE",
                "candidate_failures": candidate_failures,
                "operational_recommendation_allowed": False,
            }
        else:
            sources["wapor"] = {
                "provider": "FAO",
                "dataset": "WaPOR v3",
                "status": "NO_VALID_RSM_COVERAGE",
                "mapsets": mapsets,
                "candidate_failures": candidate_failures,
                "reason": "NO_USABLE_NATIONAL_OR_GLOBAL_RSM_PIXEL_FOR_FARM",
                "operational_recommendation_allowed": False,
            }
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
