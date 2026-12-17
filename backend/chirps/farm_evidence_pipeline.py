"""One-call farm evidence collection and conservative assessment orchestration."""
from __future__ import annotations

from datetime import date
from typing import Any, Callable

from farm_evidence_assessment import (
    FarmEvidenceAssessmentError,
    assess_farm_evidence,
)
from farm_evidence_ingestion import (
    FarmEvidenceCollectionError,
    collect_farm_evidence,
)

from forecast_root_zone_sensitivity import (
    ForecastWaterBalanceError,
    simulate_forecast_root_zone_sensitivity,
)


class FarmEvidenceEvaluationError(ValueError):
    """Raised when collected evidence cannot be safely normalized for assessment."""


def _source_evidence(collection: dict, source_name: str) -> dict | None:
    sources = collection.get("sources")
    if not isinstance(sources, dict):
        raise FarmEvidenceEvaluationError("Collected evidence sources must be an object.")
    source = sources.get(source_name)
    if not isinstance(source, dict):
        return None
    evidence = source.get("evidence")
    return evidence if isinstance(evidence, dict) else None


def build_assessment_payload(
    collection: dict,
    operations: list[dict] | None = None,
    water_balance: dict | None = None,
) -> tuple[dict, dict]:
    """Map only provider fields whose semantics match the assessment contract.

    Provider payloads remain intact in collection. Unsupported or ambiguous
    products are not coerced into another evidence type.
    """
    if not isinstance(collection, dict):
        raise FarmEvidenceEvaluationError("collection must be an object.")
    farm_context = collection.get("farm_context")
    if not isinstance(farm_context, dict):
        raise FarmEvidenceEvaluationError("Collected farm context is missing.")
    crop_code = collection.get("crop_code")
    if not isinstance(crop_code, str) or not crop_code.strip():
        return {}, {
            "status": "DEFERRED",
            "reason": "FARM_CROP_CODE_UNAVAILABLE",
            "mapped_sources": [],
            "retained_but_not_normalized": [],
        }
    timezone_name = farm_context.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        return {}, {
            "status": "DEFERRED",
            "reason": "FARM_TIMEZONE_UNRESOLVED",
            "mapped_sources": [],
            "retained_but_not_normalized": [],
        }

    assessment_date = collection.get("assessment_date")
    try:
        assessment_day = date.fromisoformat(assessment_date)
    except (TypeError, ValueError) as exc:
        raise FarmEvidenceEvaluationError(
            "collection.assessment_date must use YYYY-MM-DD."
        ) from exc
    if assessment_day.isoformat() != assessment_date:
        raise FarmEvidenceEvaluationError(
            "collection.assessment_date must be canonical YYYY-MM-DD."
        )

    farm = {
        "farm_id": collection.get("farm_id"),
        "crop_code": crop_code.strip().upper(),
        "timezone": timezone_name,
        "latitude": farm_context.get("latitude"),
        "longitude": farm_context.get("longitude"),
        "planting_date_iso": farm_context.get("planting_date_iso"),
    }
    mapped_sources = []
    retained_but_not_normalized = []

    weather = None
    weather_source = (
        collection.get("sources", {}).get("weather")
        if isinstance(collection.get("sources"), dict) else None
    )
    weather_raw = _source_evidence(collection, "weather")
    if (
        isinstance(weather_source, dict)
        and weather_source.get("status") == "AVAILABLE"
        and weather_raw is not None
        and weather_raw.get("source_id") == "open_meteo_forecast"
    ):
        records = weather_raw.get("records")
        if isinstance(records, list):
            record = next(
                (
                    item for item in records
                    if isinstance(item, dict)
                    and item.get("date") == assessment_day.isoformat()
                ),
                None,
            )
            if (
                isinstance(record, dict)
                and record.get("et0_fao_evapotranspiration") is not None
            ):
                weather = {
                    "source_id": weather_raw.get("source_id"),
                    "evidence_class": "FORECAST",
                    "valid_date": assessment_day.isoformat(),
                    "et0_mm_day": record.get("et0_fao_evapotranspiration"),
                }
                mapped_sources.append("weather")
            else:
                retained_but_not_normalized.append(
                    "weather:ASSESSMENT_DATE_ET0_MISSING"
                )
        else:
            retained_but_not_normalized.append("weather:DAILY_RECORDS_MISSING")
    else:
        retained_but_not_normalized.append(
            "weather:SOURCE_NOT_CURRENT_QUALITY_AVAILABLE_OR_EXPECTED_SOURCE"
        )

    historical_weather = _source_evidence(collection, "historical_weather")
    if historical_weather is not None:
        mapped_sources.append("historical_weather")
    else:
        retained_but_not_normalized.append("historical_weather:EVIDENCE_UNAVAILABLE")

    sentinel = None
    sentinel_scene = (
        collection.get("sources", {}).get("sentinel2", {}).get("processed_scene")
        if isinstance(collection.get("sources"), dict)
        and isinstance(collection.get("sources", {}).get("sentinel2"), dict)
        else None
    )
    if isinstance(sentinel_scene, dict):
        sentinel = {
            "source_id": "copernicus_sentinel2_l2a",
            "acquired_at": sentinel_scene.get("acquired_at"),
            "status": sentinel_scene.get("status"),
            "valid_pixel_count": sentinel_scene.get("valid_pixel_count"),
            "valid_pixel_fraction": sentinel_scene.get("valid_pixel_fraction"),
            "ndvi_median": sentinel_scene.get("ndvi_median"),
            "ndmi_median": sentinel_scene.get("ndmi_median"),
        }
        mapped_sources.append("sentinel2")
    else:
        retained_but_not_normalized.append("sentinel2:NO_PROCESSED_PARCEL_SCENE")

    soilgrids = _source_evidence(collection, "soilgrids")
    if soilgrids is not None:
        mapped_sources.append("soilgrids")
    else:
        retained_but_not_normalized.append("soilgrids:EVIDENCE_UNAVAILABLE")

    # WaPOR raster means are not automatically mapped to a relative-moisture
    # percentage. The selected mapset variable, native units and period code
    # must be explicitly normalized before this source can enter assessment.
    retained_but_not_normalized.append(
        "wapor:VARIABLE_UNIT_AND_PERIOD_NORMALIZATION_REQUIRED"
    )
    retained_but_not_normalized.append(
        "calendar:NO_AUTOMATIC_YEMEN_ZONE_CALENDAR_RESOLVER_YET"
    )

    if operations is None:
        operations = []
    if not isinstance(operations, list) or any(
        not isinstance(item, dict) for item in operations
    ):
        raise FarmEvidenceEvaluationError("operations must be a list of objects.")
    if water_balance is not None and not isinstance(water_balance, dict):
        raise FarmEvidenceEvaluationError("water_balance must be an object when supplied.")

    payload = {
        "farm": farm,
        "assessment_date": assessment_day.isoformat(),
        "weather": weather,
        "historical_weather": historical_weather,
        "operations": operations,
        "water_balance": water_balance,
        "sentinel2": sentinel,
        "wapor": None,
        "calendar": None,
        "soilgrids": soilgrids,
    }
    return payload, {
        "status": "READY",
        "mapped_sources": mapped_sources,
        "retained_but_not_normalized": retained_but_not_normalized,
    }


def _forecast_water_balance_sensitivity(
    collection: dict,
    assessment: dict,
    farm: dict,
    water_balance_input: dict | None,
) -> dict:
    evidence = assessment.get("evidence")
    if not isinstance(evidence, dict):
        return {"status": "DEFERRED", "reason": "ASSESSMENT_EVIDENCE_UNAVAILABLE"}

    weather_source = (
        collection.get("sources", {}).get("weather")
        if isinstance(collection.get("sources"), dict) else None
    )
    weather_evidence = _source_evidence(collection, "weather")
    if (
        not isinstance(weather_source, dict)
        or weather_source.get("status") != "AVAILABLE"
        or not isinstance(weather_evidence, dict)
        or weather_evidence.get("source_id") != "open_meteo_forecast"
    ):
        return {"status": "DEFERRED", "reason": "CURRENT_FORECAST_UNAVAILABLE"}

    assessment_date_text = collection.get("assessment_date")
    try:
        assessment_day = date.fromisoformat(assessment_date_text)
    except (TypeError, ValueError):
        return {"status": "DEFERRED", "reason": "ASSESSMENT_DATE_INVALID"}

    records = weather_evidence.get("records")
    if not isinstance(records, list):
        return {"status": "DEFERRED", "reason": "FORECAST_DAILY_RECORDS_UNAVAILABLE"}
    future_records = []
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("date"), str):
            continue
        try:
            record_day = date.fromisoformat(record["date"])
        except ValueError:
            continue
        if record_day > assessment_day:
            future_records.append(record)
    if not future_records:
        return {"status": "DEFERRED", "reason": "FUTURE_FORECAST_DAYS_UNAVAILABLE"}

    soil_capacity = evidence.get("soil_capacity_reference")
    envelope = (
        soil_capacity.get("outer_sensitivity_envelope")
        if isinstance(soil_capacity, dict) else None
    )
    water_balance_evidence = evidence.get("root_zone_water_balance")
    source_ids = (
        water_balance_input.get("source_ids")
        if isinstance(water_balance_input, dict) else None
    )
    if (
        isinstance(water_balance_evidence, dict)
        and water_balance_evidence.get("available") is True
        and isinstance(source_ids, list)
        and source_ids
    ):
        taw_value = water_balance_evidence.get("total_available_water_mm")
        depletion_value = water_balance_evidence.get("depletion_mm")
        state_date = water_balance_evidence.get("state_date")
        taw_range = {
            "min": taw_value,
            "max": taw_value,
            "source_ids": source_ids,
        }
        initial_range = {
            "state_date": state_date,
            "min": depletion_value,
            "max": depletion_value,
            "source_ids": source_ids,
        }
    elif isinstance(envelope, dict):
        lower_taw = envelope.get("lower_taw_mm")
        upper_taw = envelope.get("upper_taw_mm")
        if lower_taw is None or upper_taw is None:
            return {"status": "DEFERRED", "reason": "SOIL_CAPACITY_ENVELOPE_UNAVAILABLE"}
        soil_source = soil_capacity.get("soilgrids_source_id")
        crop_sources = soil_capacity.get("crop_reference_sources") or []
        taw_source_ids = [
            item for item in [soil_source, *crop_sources]
            if isinstance(item, str) and item.strip()
        ]
        if not taw_source_ids:
            return {"status": "DEFERRED", "reason": "SOIL_CAPACITY_PROVENANCE_UNAVAILABLE"}
        taw_range = {
            "min": lower_taw,
            "max": upper_taw,
            "source_ids": taw_source_ids,
        }
        initial_range = None
    else:
        return {"status": "DEFERRED", "reason": "SOIL_CAPACITY_REFERENCE_UNAVAILABLE"}

    farm_context = collection.get("farm_context") or {}
    crop_code = collection.get("crop_code")
    try:
        return simulate_forecast_root_zone_sensitivity(
            crop_code=crop_code,
            planting_date_iso=farm_context.get("planting_date_iso"),
            assessment_date=assessment_day,
            forecast_records=future_records,
            taw_range_mm=taw_range,
            initial_depletion_range_mm=initial_range,
            forecast_source_id="open_meteo_forecast",
        )
    except ForecastWaterBalanceError as exc:
        return {
            "status": "DEFERRED",
            "reason": "FORECAST_SENSITIVITY_INPUTS_INCOMPLETE_OR_INVALID",
            "detail": str(exc),
        }


def evaluate_farm_evidence(
    farm: dict,
    assessment_date: date,
    forecast_days: int = 7,
    *,
    operations: list[dict] | None = None,
    water_balance: dict | None = None,
    collector: Callable | None = None,
    collector_kwargs: dict[str, Any] | None = None,
) -> dict:
    """Collect all supported providers, then assess compatible evidence."""
    collect = collector or collect_farm_evidence
    collection = collect(
        farm,
        assessment_date,
        forecast_days,
        **(collector_kwargs or {}),
    )
    assessment_payload, mapping = build_assessment_payload(
        collection,
        operations=operations,
        water_balance=water_balance,
    )
    if mapping["status"] == "DEFERRED":
        return {
            "collection": collection,
            "assessment": None,
            "assessment_mapping": mapping,
            "assessment_status": "DEFERRED",
            "operational_recommendation_allowed": False,
        }

    try:
        assessment = assess_farm_evidence(assessment_payload)
    except FarmEvidenceAssessmentError:
        raise
    forecast_water_balance = _forecast_water_balance_sensitivity(
        collection,
        assessment,
        farm,
        water_balance,
    )
    return {
        "collection": collection,
        "assessment": assessment,
        "assessment_mapping": mapping,
        "forecast_water_balance": forecast_water_balance,
        "assessment_status": "COMPLETED",
        "operational_recommendation_allowed": False,
    }
