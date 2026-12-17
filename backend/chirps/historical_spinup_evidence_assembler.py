"""Assemble qualified historical daily evidence for root-zone replay.

This module is an evidence adapter, not a sensor, irrigation controller, or
current-state estimator. It replays only the contiguous ERA5 window that is
actually available and explicitly reports the publication-lag gap to the
farm assessment date.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math
from typing import Any
from zoneinfo import ZoneInfo

from crop_reference_catalog import CropReferenceError, load_crop_catalog
from crop_phenology import CropPhenologyError, resolve_crop_phenology
from crop_stage_root_depth import (
    CropRootDepthError,
    resolve_crop_stage_root_depth,
)
from crop_soil_capacity import (
    CropSoilCapacityError,
    SOIL_LAYERS_M,
    build_stage_specific_soil_capacity_reference,
)
from historical_root_zone_spinup import (
    HistoricalSpinupError,
    replay_historical_root_zone_balance,
)


HISTORICAL_WEATHER_SOURCE_ID = "open_meteo_era5_seamless_reanalysis"
SOILGRIDS_SOURCE_ID = "isric_soilgrids_v2_wcs_water_retention"
MAX_ASSEMBLY_DAYS = 366


class HistoricalSpinupAssemblyError(ValueError):
    """Raised only for malformed assembly inputs, not unavailable evidence."""


def _deferred(reason: str, **details: Any) -> dict:
    return {
        "status": "DEFERRED",
        "reason": reason,
        "details": details,
        "current_state_available": False,
        "operational_recommendation_allowed": False,
        "irrigation_instruction": None,
    }


def _iso_date(value: Any, label: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalSpinupAssemblyError(
            f"{label} must use canonical YYYY-MM-DD."
        ) from exc
    if parsed.isoformat() != value:
        raise HistoricalSpinupAssemblyError(
            f"{label} must use canonical YYYY-MM-DD."
        )
    return parsed


def _number(value: Any, label: str, low: float, high: float) -> float:
    if isinstance(value, bool):
        raise HistoricalSpinupAssemblyError(f"{label} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise HistoricalSpinupAssemblyError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise HistoricalSpinupAssemblyError(
            f"{label} must be finite and within [{low}, {high}]."
        )
    return number


def _crop_reference(crop_code: str) -> dict | None:
    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise HistoricalSpinupAssemblyError(
            "Versioned crop reference catalogue is unavailable."
        ) from exc
    if catalog.get("operational_use_allowed") is not False:
        raise HistoricalSpinupAssemblyError(
            "Crop reference catalogue must remain non-operational."
        )
    return next(
        (
            item for item in catalog.get("crops", [])
            if item.get("code") == crop_code
        ),
        None,
    )


def _irrigation_event_ids_by_local_date(
    operations: list[dict] | None,
    farm_id: str,
    timezone_name: str,
    target_plot_id: str | None,
) -> dict[str, list[str]]:
    if operations is None:
        return {}
    if not isinstance(operations, list):
        raise HistoricalSpinupAssemblyError("operations must be a list.")
    try:
        local_zone = ZoneInfo(timezone_name)
    except Exception as exc:
        raise HistoricalSpinupAssemblyError(
            "Farm timezone is invalid for irrigation-operation attribution."
        ) from exc

    grouped: dict[str, list[str]] = {}
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise HistoricalSpinupAssemblyError(
                f"operations[{index}] must be an object."
            )
        operation_farm_id = operation.get("farm_id")
        if not isinstance(operation_farm_id, str) or not operation_farm_id.strip():
            raise HistoricalSpinupAssemblyError(
                f"operations[{index}].farm_id is required."
            )
        if operation_farm_id != farm_id:
            continue
        operation_plot_id = operation.get("plot_id")
        if target_plot_id is None:
            if operation_plot_id is not None:
                continue
        elif operation_plot_id not in (None, target_plot_id):
            continue
        if operation.get("type") != "IRRIGATION":
            continue

        raw_timestamp = operation.get("occurred_at")
        try:
            occurred_at = datetime.fromisoformat(
                raw_timestamp.replace("Z", "+00:00")
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise HistoricalSpinupAssemblyError(
                f"operations[{index}].occurred_at must be an ISO timestamp."
            ) from exc
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            raise HistoricalSpinupAssemblyError(
                f"operations[{index}].occurred_at must include a timezone."
            )
        operation_id = operation.get("operation_id")
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise HistoricalSpinupAssemblyError(
                f"operations[{index}].operation_id is required."
            )
        local_day = occurred_at.astimezone(local_zone).date().isoformat()
        grouped.setdefault(local_day, []).append(operation_id.strip())
    return grouped


def assemble_historical_root_zone_spinup(
    *,
    collection: dict,
    assessment: dict,
    farm: dict,
    operations: list[dict] | None = None,
) -> dict:
    """Build daily ERA5/Kc/root-depth/TAW inputs and run bounded historical replay.

    The result ends on the last published ERA5 day, not the assessment date.
    Incomplete irrigation logs remain unknown [0, TAW]; logged event depths
    are not reinterpreted as net root-zone irrigation without verified units,
    efficiency, wetted fraction, and complete daily log coverage.
    """
    if not isinstance(collection, dict) or not isinstance(assessment, dict):
        raise HistoricalSpinupAssemblyError(
            "collection and assessment must be objects."
        )
    if not isinstance(farm, dict):
        raise HistoricalSpinupAssemblyError("farm must be an object.")

    evidence = assessment.get("evidence")
    if not isinstance(evidence, dict):
        return _deferred("ASSESSMENT_EVIDENCE_UNAVAILABLE")

    farm_context = collection.get("farm_context")
    if not isinstance(farm_context, dict):
        return _deferred("FARM_CONTEXT_UNAVAILABLE")
    planting_text = farm_context.get("planting_date_iso")
    if not isinstance(planting_text, str) or not planting_text.strip():
        return _deferred("PLANTING_DATE_UNAVAILABLE")
    planting_day = _iso_date(planting_text, "farm_context.planting_date_iso")

    assessment_text = collection.get("assessment_date")
    assessment_day = _iso_date(assessment_text, "collection.assessment_date")
    if planting_day > assessment_day:
        return _deferred("PLANTING_DATE_AFTER_ASSESSMENT_DATE")

    crop_code = collection.get("crop_code")
    if not isinstance(crop_code, str) or not crop_code.strip():
        return _deferred("CROP_CODE_UNAVAILABLE")
    crop_code = crop_code.strip().upper()

    timezone_name = farm_context.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        return _deferred("FARM_TIMEZONE_UNRESOLVED")

    historical = evidence.get("historical_weather")
    if not isinstance(historical, dict) or historical.get("available") is not True:
        return _deferred("QUALIFIED_HISTORICAL_WEATHER_UNAVAILABLE")
    if (
        historical.get("source_id") != HISTORICAL_WEATHER_SOURCE_ID
        or historical.get("evidence_class") != "MODEL_ESTIMATE"
        or historical.get("data_kind") != "REANALYSIS_NOT_FIELD_OBSERVATION"
        or historical.get("timezone_match") is not True
        or historical.get("coordinates_match") is not True
        or historical.get("raw_precipitation_is_effective_rainfall") is not False
        or historical.get("operational_use_allowed") is not False
    ):
        return _deferred("HISTORICAL_WEATHER_PROVENANCE_OR_QUALITY_NOT_QUALIFIED")

    date_window = historical.get("date_window")
    if not isinstance(date_window, dict):
        return _deferred("HISTORICAL_WEATHER_DATE_WINDOW_MISSING")
    start_day = _iso_date(date_window.get("start_date"), "historical_weather.start_date")
    end_day = _iso_date(date_window.get("end_date"), "historical_weather.end_date")
    if start_day != planting_day:
        return _deferred(
            "HISTORICAL_WINDOW_DOES_NOT_REACH_PLANTING_DATE",
            planting_date=planting_day.isoformat(),
            available_start_date=start_day.isoformat(),
        )
    day_count = (end_day - start_day).days + 1
    if not 1 <= day_count <= MAX_ASSEMBLY_DAYS:
        return _deferred(
            "HISTORICAL_WINDOW_OUTSIDE_REPLAY_LIMIT",
            day_count=day_count,
            maximum_days=MAX_ASSEMBLY_DAYS,
        )
    if end_day > assessment_day:
        return _deferred("HISTORICAL_WEATHER_ENDS_AFTER_ASSESSMENT_DATE")

    publication_lag = historical.get("publication_delay_days")
    if (
        isinstance(publication_lag, bool)
        or not isinstance(publication_lag, int)
        or publication_lag < 1
    ):
        return _deferred("HISTORICAL_PUBLICATION_LAG_METADATA_MISSING")
    if end_day > assessment_day - timedelta(days=publication_lag):
        return _deferred(
            "HISTORICAL_WEATHER_WINDOW_VIOLATES_PUBLICATION_LAG",
            publication_delay_days=publication_lag,
            historical_end_date=end_day.isoformat(),
            assessment_date=assessment_day.isoformat(),
        )

    daily_weather = historical.get("daily_records")
    if not isinstance(daily_weather, list) or len(daily_weather) != day_count:
        return _deferred(
            "HISTORICAL_WEATHER_DAILY_COVERAGE_INCOMPLETE",
            expected_days=day_count,
            available_days=len(daily_weather) if isinstance(daily_weather, list) else None,
        )

    soilgrids = evidence.get("soilgrids")
    if (
        not isinstance(soilgrids, dict)
        or soilgrids.get("available") is not True
        or soilgrids.get("source_id") != SOILGRIDS_SOURCE_ID
        or soilgrids.get("evidence_class") != "MODEL_ESTIMATE"
        or soilgrids.get("operational_use_allowed") is not False
    ):
        return _deferred("ASSESSED_SOILGRIDS_PROFILE_UNAVAILABLE")

    crop = _crop_reference(crop_code)
    if crop is None:
        return _deferred("CROP_NOT_IN_VERSIONED_REFERENCE_CATALOGUE")
    p_value = _number(crop.get("p_at_etc_5"), "crop.p_at_etc_5", 0.1, 0.8)
    crop_sources = crop.get("sources")
    if (
        not isinstance(crop_sources, list)
        or not crop_sources
        or any(not isinstance(item, str) or not item.strip() for item in crop_sources)
    ):
        return _deferred("CROP_REFERENCE_PROVENANCE_UNAVAILABLE")

    farm_id = collection.get("farm_id")
    if not isinstance(farm_id, str) or not farm_id.strip():
        return _deferred("FARM_ID_UNAVAILABLE")
    try:
        irrigation_event_ids = _irrigation_event_ids_by_local_date(
            operations,
            farm_id,
            timezone_name,
            farm.get("plot_id"),
        )
    except HistoricalSpinupAssemblyError as exc:
        return _deferred("IRRIGATION_OPERATION_LOG_INVALID", detail=str(exc))

    profile_depth = SOIL_LAYERS_M[-1][2]
    profile_source_ids = [
        f"{SOILGRIDS_SOURCE_ID}:profile_0_to_{int(profile_depth * 100)}cm"
    ]
    daily_inputs = []
    missing_weather_dates = []
    unavailable_crop_dates = []
    unavailable_soil_dates = []

    for index, weather_day in enumerate(daily_weather):
        expected_day = planting_day + timedelta(days=index)
        if not isinstance(weather_day, dict) or weather_day.get("date") != expected_day.isoformat():
            return _deferred(
                "HISTORICAL_WEATHER_DATES_NOT_CONTIGUOUS",
                expected_date=expected_day.isoformat(),
                record_index=index,
            )
        et0 = weather_day.get("et0_reference_mm_day")
        raw_rain = weather_day.get("raw_precipitation_mm_day")
        if (
            weather_day.get("usable_for_daily_water_balance") is not True
            or et0 is None
            or raw_rain is None
        ):
            missing_weather_dates.append(expected_day.isoformat())
            continue
        try:
            et0_value = _number(et0, f"{expected_day}.et0_reference_mm_day", 0.0, 25.0)
            rain_value = _number(
                raw_rain, f"{expected_day}.raw_precipitation_mm_day", 0.0, 1000.0
            )
            days_after_planting = index + 1
            root_result = resolve_crop_stage_root_depth(
                crop_code=crop_code,
                days_after_planting=days_after_planting,
                soil_profile_depth_m=profile_depth,
                soil_profile_source_ids=profile_source_ids,
            )
            if root_result.get("status") != "AVAILABLE_REFERENCE_PRIOR":
                unavailable_crop_dates.append({
                    "date": expected_day.isoformat(),
                    "root_depth_status": root_result.get("status"),
                    "reason": root_result.get("reason"),
                })
                continue
            root_range = dict(root_result["root_depth_range_m"])
            root_range["source_ids"] = sorted(set([
                *root_range.get("source_ids", []),
                *profile_source_ids,
            ]))
            capacity = build_stage_specific_soil_capacity_reference(
                crop_code,
                root_range,
                soilgrids,
            )
            if (
                capacity.get("status") != "STAGE_TAW_RANGE_AVAILABLE"
                or not isinstance(capacity.get("taw_range_mm"), dict)
            ):
                unavailable_soil_dates.append({
                    "date": expected_day.isoformat(),
                    "status": capacity.get("status"),
                    "reason": capacity.get("reason"),
                    "quality_conflict_layers": capacity.get("quality_conflict_layers", []),
                })
                continue

            phenology = resolve_crop_phenology(
                crop_code,
                planting_day.isoformat(),
                expected_day,
            )
            kc_range = phenology.get("kc_reference_range")
            if (
                not isinstance(kc_range, dict)
                or kc_range.get("min") is None
                or kc_range.get("max") is None
                or phenology.get("status") not in {"STAGE_RESOLVED", "STAGE_AMBIGUOUS"}
            ):
                unavailable_crop_dates.append({
                    "date": expected_day.isoformat(),
                    "phenology_status": phenology.get("status"),
                    "reason": phenology.get("reason"),
                })
                continue

            daily = {
                "date": expected_day.isoformat(),
                "et0_mm_day": et0_value,
                "et0_source_ids": [HISTORICAL_WEATHER_SOURCE_ID],
                "kc_range": {
                    "min": _number(kc_range["min"], "kc_range.min", 0.0, 2.5),
                    "max": _number(kc_range["max"], "kc_range.max", 0.0, 2.5),
                    "source_ids": sorted(set([
                        *crop_sources,
                        "FAO56_TABLE11_STAGE_TIMING",
                    ])),
                },
                "p_at_et0_5_range": {
                    "min": p_value,
                    "max": p_value,
                    "source_ids": list(crop_sources),
                },
                "root_depth_range_m": root_range,
                "taw_range_mm": capacity["taw_range_mm"],
                "raw_precipitation_mm": rain_value,
                "precipitation_source_ids": [HISTORICAL_WEATHER_SOURCE_ID],
            }
            event_ids = irrigation_event_ids.get(expected_day.isoformat(), [])
            if event_ids:
                # Logged events are retained as provenance, but the app does
                # not certify a complete log or net field application depth.
                # The replay engine therefore keeps the conservative [0, TAW]
                # irrigation interval for this day.
                daily["net_irrigation_bound_mm"] = {
                    "min": 0.0,
                    "max": capacity["taw_range_mm"]["max"],
                    "source_ids": sorted(set([
                        *event_ids,
                        "IRRIGATION_LOG_COMPLETENESS_AND_NET_DEPTH_UNVERIFIED",
                    ])),
                    "quantity_bases": ["PARTIAL_OPERATION_LOG_NOT_PROVEN_COMPLETE"],
                }
            daily_inputs.append(daily)
        except (
            HistoricalSpinupError,
            CropPhenologyError,
            CropRootDepthError,
            CropSoilCapacityError,
            HistoricalSpinupAssemblyError,
        ) as exc:
            return _deferred(
                "DAILY_EVIDENCE_ASSEMBLY_FAILED",
                date=expected_day.isoformat(),
                detail=str(exc),
            )

    if missing_weather_dates:
        return _deferred(
            "HISTORICAL_WEATHER_HAS_GAPS_OR_MISSING_WATER_VARIABLES",
            missing_dates=missing_weather_dates,
        )
    if unavailable_crop_dates:
        return _deferred(
            "CROP_STAGE_OR_ROOT_DEPTH_REFERENCE_UNAVAILABLE",
            dates=unavailable_crop_dates,
        )
    if unavailable_soil_dates:
        quality_conflict_dates = [
            item for item in unavailable_soil_dates
            if item.get("reason") == "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_DEPTH_LAYER"
            or item.get("quality_conflict_layers")
        ]
        if quality_conflict_dates:
            return _deferred(
                "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_ROOT_DEPTH",
                dates=quality_conflict_dates,
            )
        return _deferred(
            "STAGE_SPECIFIC_SOIL_CAPACITY_UNAVAILABLE",
            dates=unavailable_soil_dates,
        )
    if len(daily_inputs) != day_count:
        return _deferred(
            "ASSEMBLED_DAILY_RECORD_COUNT_MISMATCH",
            expected_days=day_count,
            assembled_days=len(daily_inputs),
        )

    try:
        replay = replay_historical_root_zone_balance(
            crop_code=crop_code,
            planting_date_iso=planting_day.isoformat(),
            assessment_date=end_day,
            daily_records=daily_inputs,
            initial_depletion_range_mm=None,
        )
    except HistoricalSpinupError as exc:
        return _deferred("HISTORICAL_REPLAY_REJECTED_INPUTS", detail=str(exc))

    uncovered_recent_dates = [
        (end_day + timedelta(days=offset)).isoformat()
        for offset in range(1, (assessment_day - end_day).days + 1)
    ]
    return {
        "status": "HISTORICAL_REPLAY_COMPLETE_NOT_CURRENT"
        if uncovered_recent_dates
        else "HISTORICAL_REPLAY_COMPLETE",
        "replay": replay,
        "historical_source_id": HISTORICAL_WEATHER_SOURCE_ID,
        "historical_end_date": end_day.isoformat(),
        "assessment_date": assessment_day.isoformat(),
        "uncovered_recent_dates": uncovered_recent_dates,
        "current_state_available": not uncovered_recent_dates,
        "initial_state_known": False,
        "irrigation_log_completeness_verified": False,
        "irrigation_event_count_retained": sum(
            len(items) for day, items in irrigation_event_ids.items()
            if planting_day.isoformat() <= day <= end_day.isoformat()
        ),
        "raw_precipitation_used_as_effective_rainfall": False,
        "soilgrids_used_as_field_measurement": False,
        "root_depth_used_as_field_measurement": False,
        "operational_recommendation_allowed": False,
        "irrigation_instruction": None,
        "limitations": [
            "Replay ends on the last available ERA5 date and does not estimate the unpublished recent-day gap.",
            "The planting-day depletion state is unknown and is bounded across the full planting-day TAW interval.",
            "Raw ERA5 precipitation is bounded as effective rainfall from zero to raw precipitation.",
            "Irrigation event records are provenance only unless complete daily coverage and net application depth are verified.",
            "FAO crop-stage and AquaCrop root-depth values are model reference priors, not locally observed crop development.",
            "SoilGrids is a static global model estimate, not a field soil-water measurement.",
            "The interval is not a probability or confidence interval and cannot authorize irrigation.",
        ],
    }
