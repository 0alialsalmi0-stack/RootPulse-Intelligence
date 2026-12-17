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
    return {
        "collection": collection,
        "assessment": assessment,
        "assessment_mapping": mapping,
        "assessment_status": "COMPLETED",
        "operational_recommendation_allowed": False,
    }
