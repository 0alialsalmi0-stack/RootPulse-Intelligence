"""One-call farm evidence collection and conservative assessment orchestration."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math
from typing import Any, Callable
from zoneinfo import ZoneInfo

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

from historical_spinup_evidence_assembler import (
    HistoricalSpinupAssemblyError,
    assemble_historical_root_zone_spinup,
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


def _normalize_wapor_rsm_for_assessment(collection: dict, assessment_day: date) -> tuple[dict | None, str]:
    """Normalize only explicit WaPOR v3 dekadal RSM polygon summaries.

    The supported mapset grid sizes are pinned to the WaPOR v3 product
    specification: L1 RSM is 300 m and L2 RSM is 100 m. Other variables,
    periods, units, point samples, or incomplete polygon support are retained
    as source evidence but are not promoted into the farm assessment.
    """
    sources = collection.get("sources")
    source = sources.get("wapor") if isinstance(sources, dict) else None
    if not isinstance(source, dict):
        return None, "wapor:SOURCE_RESULT_UNAVAILABLE"
    if source.get("status") != "AVAILABLE":
        return None, f"wapor:{source.get('reason') or source.get('status') or 'NOT_AVAILABLE'}"
    summary = source.get("polygon_summary")
    if not isinstance(summary, dict):
        return None, "wapor:POLYGON_SUMMARY_MISSING"

    mapset_code = summary.get("mapset_code")
    resolution_by_mapset = {
        "L1-RSM-D": 300.0,
        "L2-RSM-D": 100.0,
    }
    if mapset_code not in resolution_by_mapset or summary.get("variable") != "RSM":
        return None, "wapor:SELECTED_PRODUCT_IS_NOT_SUPPORTED_DEKADAL_RSM"

    temporal = summary.get("temporal_support")
    if not isinstance(temporal, dict):
        return None, "wapor:TEMPORAL_SUPPORT_METADATA_MISSING"
    raw_period_end = temporal.get("end_date")
    if not isinstance(raw_period_end, str) or len(raw_period_end) < 10:
        return None, "wapor:PERIOD_END_MISSING"
    try:
        period_end = date.fromisoformat(raw_period_end[:10])
    except ValueError:
        return None, "wapor:PERIOD_END_INVALID"
    if period_end.isoformat() != raw_period_end[:10] or period_end > assessment_day:
        return None, "wapor:PERIOD_END_AFTER_ASSESSMENT_OR_INVALID"

    unit = summary.get("unit")
    if not isinstance(unit, str):
        return None, "wapor:UNIT_METADATA_MISSING"
    normalized_unit = unit.strip().lower()
    statistics = summary.get("statistics")
    if not isinstance(statistics, dict):
        return None, "wapor:STATISTICS_MISSING"
    raw_value = statistics.get("mean")
    if isinstance(raw_value, bool):
        return None, "wapor:RSM_MEAN_INVALID"
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None, "wapor:RSM_MEAN_INVALID"
    if not math.isfinite(value):
        return None, "wapor:RSM_MEAN_INVALID"

    if normalized_unit not in {"%", "percent", "percentage", "1", "-", "fraction", "dimensionless"}:
        return None, "wapor:RSM_UNIT_NOT_RECOGNIZED"
    scale_factor = summary.get("scale_factor")
    if isinstance(scale_factor, bool):
        return None, "wapor:RSM_SCALE_FACTOR_INVALID"
    try:
        scale_factor = float(scale_factor)
    except (TypeError, ValueError):
        return None, "wapor:RSM_SCALE_FACTOR_MISSING"
    if not math.isfinite(scale_factor) or scale_factor == 0.0:
        return None, "wapor:RSM_SCALE_FACTOR_INVALID"

    # WaPOR RSM is a normalized relative root-zone moisture fraction:
    # 0 = wilting point and 1 = field capacity. The catalogue may label the
    # layer as percent with scale 0.001, but after raster scaling its physical
    # domain remains 0..1; convert that fraction to a display percentage.
    if 0.0 <= value <= 1.0:
        relative_moisture_percent = value * 100.0
        normalization = "WAPOR_RSM_NORMALIZED_FRACTION_MULTIPLIED_BY_100"
    elif (
        normalized_unit in {"%", "percent", "percentage"}
        and scale_factor == 1.0
        and 1.0 < value <= 100.0
    ):
        relative_moisture_percent = value
        normalization = "PUBLISHED_PERCENT_IDENTITY_SCALE"
    else:
        return None, "wapor:RSM_VALUE_OUT_OF_PRODUCT_DOMAIN"

    valid_count = summary.get("valid_pixel_count")
    valid_fraction = summary.get("valid_pixel_fraction")
    coverage_fraction = summary.get("geometry_coverage_fraction")
    if (
        isinstance(valid_count, bool) or not isinstance(valid_count, int)
        or valid_count < 3
    ):
        return None, "wapor:INSUFFICIENT_VALID_PIXELS"
    try:
        valid_fraction = float(valid_fraction)
        coverage_fraction = float(coverage_fraction)
    except (TypeError, ValueError):
        return None, "wapor:SPATIAL_SUPPORT_METADATA_MISSING"
    if (
        not math.isfinite(valid_fraction)
        or not 0.5 <= valid_fraction <= 1.0
        or not math.isfinite(coverage_fraction)
        or coverage_fraction < 0.9
        or summary.get("quality_status") != "SPATIAL_SUPPORT_AVAILABLE"
    ):
        return None, "wapor:SPATIAL_SUPPORT_INSUFFICIENT"

    if summary.get("not_direct_root_zone_measurement") is not True:
        return None, "wapor:ROOT_ZONE_SEMANTICS_NOT_DECLARED"

    source_id = summary.get("source_id")
    expected_source_id = (
        "fao_wapor_v3_l1" if mapset_code.startswith("L1-")
        else "fao_wapor_v3_l2"
    )
    if source_id != expected_source_id:
        return None, "wapor:SOURCE_ID_DOES_NOT_MATCH_MAPSET"

    return {
        "source_id": source_id,
        "period_end": period_end.isoformat(),
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        "relative_moisture_percent": relative_moisture_percent,
        "valid_pixel_count": valid_count,
        "valid_pixel_fraction": valid_fraction,
        "spatial_resolution_m": resolution_by_mapset[mapset_code],
        "not_direct_root_zone_measurement": True,
        "mapset_code": mapset_code,
        "raster_code": summary.get("raster_code"),
        "period_code": summary.get("period_code"),
        "unit_as_published": unit.strip(),
        "normalization": normalization,
        "scale_factor": scale_factor,
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "operational_recommendation_allowed": False,
    }, "wapor:WAPOR_RSM_NORMALIZED"


def _normalize_wapor_context_product(
    collection: dict, assessment_day: date, variable: str
) -> tuple[dict | None, str]:
    product_name = variable.lower()
    sources = collection.get("sources")
    source = sources.get("wapor") if isinstance(sources, dict) else None
    products = source.get("additional_products") if isinstance(source, dict) else None
    product = products.get(product_name) if isinstance(products, dict) else None
    if not isinstance(product, dict):
        return None, f"wapor_{product_name}:PRODUCT_EVIDENCE_UNAVAILABLE"
    if product.get("status") != "AVAILABLE":
        return None, f"wapor_{product_name}:{product.get('reason') or product.get('status') or 'NOT_AVAILABLE'}"
    summary = product.get("polygon_summary")
    if not isinstance(summary, dict):
        return None, f"wapor_{product_name}:POLYGON_SUMMARY_MISSING"
    mapset = summary.get("mapset_code")
    parts = mapset.split("-") if isinstance(mapset, str) else []
    suffixes = {"AETI": {"D"}, "GBWP": {"S", "Y"}}
    if len(parts) != 3 or parts[0] not in {"L1", "L2"} or parts[1] != variable or parts[2] not in suffixes[variable] or summary.get("variable") != variable or product.get("mapset_code") != mapset:
        return None, f"wapor_{product_name}:MAPSET_VARIABLE_MISMATCH"
    expected_source = "fao_wapor_v3_l1" if parts[0] == "L1" else "fao_wapor_v3_l2"
    if summary.get("source_id") != expected_source:
        return None, f"wapor_{product_name}:SOURCE_ID_DOES_NOT_MATCH_MAPSET"
    temporal = summary.get("temporal_support")
    if not isinstance(temporal, dict):
        return None, f"wapor_{product_name}:TEMPORAL_SUPPORT_METADATA_MISSING"
    try:
        start = date.fromisoformat(str(temporal.get("start_date"))[:10])
        end = date.fromisoformat(str(temporal.get("end_date"))[:10])
    except ValueError:
        return None, f"wapor_{product_name}:TEMPORAL_SUPPORT_INVALID"
    if start.isoformat() != str(temporal.get("start_date"))[:10] or end.isoformat() != str(temporal.get("end_date"))[:10] or start > end:
        return None, f"wapor_{product_name}:TEMPORAL_SUPPORT_INVALID"
    if end > assessment_day:
        return None, f"wapor_{product_name}:PERIOD_END_AFTER_ASSESSMENT"
    unit = summary.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        return None, f"wapor_{product_name}:UNIT_METADATA_MISSING"
    unit_key = unit.strip().lower().replace(" ", "").replace("³", "3").replace("^", "").replace("−", "-").replace("⁻¹", "-1")
    caption = str(summary.get("measure_caption") or "").lower()
    stats = summary.get("statistics")
    if not isinstance(stats, dict):
        return None, f"wapor_{product_name}:STATISTICS_MISSING"
    try:
        mean, median_value = float(stats.get("mean")), float(stats.get("median"))
    except (TypeError, ValueError):
        return None, f"wapor_{product_name}:STATISTICS_INVALID"
    if not math.isfinite(mean) or not math.isfinite(median_value):
        return None, f"wapor_{product_name}:STATISTICS_INVALID"

    if variable == "AETI":
        if unit_key not in {"mm/day", "mmd-1", "mmday-1"}:
            return None, "wapor_aeti:UNIT_NOT_RECOGNIZED_AS_MM_PER_DAY"
        if "aeti" not in caption and "actual evapotranspiration" not in caption:
            return None, "wapor_aeti:MEASURE_SEMANTICS_NOT_DECLARED"
        period_days = (end - start).days + 1
        if not 1 <= period_days <= 31:
            return None, "wapor_aeti:DEKADAL_PERIOD_INVALID"
        values = {
            "mean_mm_day": mean, "median_mm_day": median_value,
            "period_depth_mm": mean * period_days, "period_days": period_days,
            "includes_interception": True,
        }
        normalized_unit = "mm/day"
        role = "ACTUAL_ET_AND_INTERCEPTION_CONTEXT"
    else:
        if unit_key not in {"kg/m3", "kgm-3", "kgm3-1"}:
            return None, "wapor_gbwp:UNIT_NOT_RECOGNIZED_AS_KG_PER_M3"
        if "gbwp" not in caption and "gross biomass water productivity" not in caption:
            return None, "wapor_gbwp:MEASURE_SEMANTICS_NOT_DECLARED"
        values = {
            "mean_kg_m3": mean, "median_kg_m3": median_value,
            "metric_semantics": "GROSS_BIOMASS_WATER_PRODUCTIVITY_NOT_CROP_YIELD",
        }
        normalized_unit = "kg/m3"
        role = "GROSS_BIOMASS_WATER_PRODUCTIVITY_CONTEXT"

    pixels = summary.get("valid_pixel_count")
    try:
        fraction = float(summary.get("valid_pixel_fraction"))
        coverage = float(summary.get("geometry_coverage_fraction"))
    except (TypeError, ValueError):
        return None, f"wapor_{product_name}:SPATIAL_SUPPORT_METADATA_MISSING"
    if isinstance(pixels, bool) or not isinstance(pixels, int) or pixels < 3 or not math.isfinite(fraction) or not 0.5 <= fraction <= 1 or not math.isfinite(coverage) or coverage < 0.9 or summary.get("quality_status") != "SPATIAL_SUPPORT_AVAILABLE":
        return None, f"wapor_{product_name}:SPATIAL_SUPPORT_INSUFFICIENT"
    return {
        "source_id": expected_source, "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "variable": variable, "role": role, "mapset_code": mapset,
        "raster_code": summary.get("raster_code"),
        "period_code": summary.get("period_code") or temporal.get("period_code"),
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "unit": normalized_unit, **values,
        "valid_pixel_count": pixels, "valid_pixel_fraction": fraction,
        "geometry_coverage_fraction": coverage,
        "spatial_resolution_m": 300.0 if parts[0] == "L1" else 100.0,
        "measure_caption": summary.get("measure_caption"),
        "quality_status": "SPATIAL_SUPPORT_AVAILABLE",
        "operational_recommendation_allowed": False,
        "not_field_measurement": True,
    }, f"wapor_{product_name}:NORMALIZED_REMOTE_SENSING_PRODUCT"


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

    terrain_source = (
        collection.get("sources", {}).get("terrain")
        if isinstance(collection.get("sources"), dict) else None
    )
    terrain = _source_evidence(collection, "terrain")
    if (
        isinstance(terrain_source, dict)
        and terrain_source.get("status") in {"AVAILABLE", "PARTIAL"}
        and terrain is not None
    ):
        mapped_sources.append("terrain")
    else:
        terrain = None
        retained_but_not_normalized.append(
            "terrain:DEM_EVIDENCE_UNAVAILABLE_OR_SPATIAL_SUPPORT_INSUFFICIENT"
        )

    wapor, wapor_mapping_status = _normalize_wapor_rsm_for_assessment(
        collection, assessment_day
    )
    if wapor is not None:
        mapped_sources.append("wapor")
    else:
        retained_but_not_normalized.append(wapor_mapping_status)
    wapor_aeti, aeti_status = _normalize_wapor_context_product(collection, assessment_day, "AETI")
    if wapor_aeti is not None:
        mapped_sources.append("wapor_aeti")
    else:
        retained_but_not_normalized.append(aeti_status)
    wapor_gbwp, gbwp_status = _normalize_wapor_context_product(collection, assessment_day, "GBWP")
    if wapor_gbwp is not None:
        mapped_sources.append("wapor_gbwp")
    else:
        retained_but_not_normalized.append(gbwp_status)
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
        "wapor": wapor,
        "wapor_aeti": wapor_aeti,
        "wapor_gbwp": wapor_gbwp,
        "calendar": None,
        "soilgrids": soilgrids,
        "terrain": terrain,
    }
    return payload, {
        "status": "READY",
        "mapped_sources": mapped_sources,
        "retained_but_not_normalized": retained_but_not_normalized,
    }


def _operation_bounds_by_local_date(
    operations: list[dict],
    farm_id: str,
    timezone_name: str,
    target_plot_id: str | None,
    taw_max_mm: float,
) -> dict[str, dict]:
    try:
        farm_timezone = ZoneInfo(timezone_name)
    except Exception as exc:
        raise FarmEvidenceEvaluationError("Farm timezone is invalid for operation replay.") from exc

    grouped: dict[str, dict] = {}
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise FarmEvidenceEvaluationError(f"operations[{index}] must be an object.")
        operation_farm_id = operation.get("farm_id")
        if not isinstance(operation_farm_id, str) or not operation_farm_id.strip():
            raise FarmEvidenceEvaluationError(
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

        raw_occurred_at = operation.get("occurred_at")
        try:
            occurred_at = datetime.fromisoformat(
                raw_occurred_at.replace("Z", "+00:00")
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise FarmEvidenceEvaluationError(
                f"operations[{index}].occurred_at must be an ISO timestamp."
            ) from exc
        if occurred_at.tzinfo is None:
            raise FarmEvidenceEvaluationError(
                f"operations[{index}].occurred_at must include a timezone."
            )
        local_date = occurred_at.astimezone(farm_timezone).date().isoformat()
        operation_type = operation.get("type")
        if operation_type not in {"IRRIGATION", "OBSERVED_RAINFALL", "FIELD_OBSERVATION"}:
            raise FarmEvidenceEvaluationError(
                f"operations[{index}].type is unsupported."
            )
        if operation_type == "FIELD_OBSERVATION":
            continue

        quantity_basis = operation.get("quantity_basis")
        operation_id = operation.get("operation_id")
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise FarmEvidenceEvaluationError(
                f"operations[{index}].operation_id is required for provenance."
            )
        water_depth = operation.get("water_depth_mm")
        if operation_type == "OBSERVED_RAINFALL":
            if quantity_basis not in {"MEASURED", "ESTIMATED"} or water_depth is None:
                raise FarmEvidenceEvaluationError(
                    "Observed rainfall operations require a measured or estimated depth."
                )
            if isinstance(water_depth, bool):
                raise FarmEvidenceEvaluationError("Observed rainfall depth must be numeric.")
            try:
                depth = float(water_depth)
            except (TypeError, ValueError) as exc:
                raise FarmEvidenceEvaluationError(
                    "Observed rainfall depth must be numeric."
                ) from exc
            if not math.isfinite(depth) or not 0 < depth <= 1000:
                raise FarmEvidenceEvaluationError(
                    "Observed rainfall depth must be finite and within (0, 1000] mm."
                )
        elif water_depth is None:
            if quantity_basis != "NOT_QUANTIFIED":
                raise FarmEvidenceEvaluationError(
                    "Unquantified irrigation must use NOT_QUANTIFIED quantity basis."
                )
            depth = None
        else:
            if quantity_basis not in {"MEASURED", "ESTIMATED"}:
                raise FarmEvidenceEvaluationError(
                    "Quantified irrigation must use MEASURED or ESTIMATED quantity basis."
                )
            if isinstance(water_depth, bool):
                raise FarmEvidenceEvaluationError("Irrigation depth must be numeric.")
            try:
                depth = float(water_depth)
            except (TypeError, ValueError) as exc:
                raise FarmEvidenceEvaluationError(
                    "Irrigation depth must be numeric."
                ) from exc
            if not math.isfinite(depth) or not 0 < depth <= 10000:
                raise FarmEvidenceEvaluationError(
                    "Irrigation depth must be finite and within (0, 10000] mm."
                )

        entry = grouped.setdefault(local_date, {
            "observed_rainfall_mm": 0.0,
            "has_observed_rainfall": False,
            "irrigation_gross_upper_mm": 0.0,
            "has_unquantified_irrigation": False,
            "rainfall_source_ids": [],
            "estimated_rainfall_source_ids": [],
            "irrigation_source_ids": [],
            "rainfall_quantity_bases": [],
            "irrigation_quantity_bases": [],
        })
        if operation_type == "OBSERVED_RAINFALL":
            if quantity_basis == "MEASURED":
                entry["observed_rainfall_mm"] += depth
                entry["has_observed_rainfall"] = True
                entry["rainfall_source_ids"].append(operation_id.strip())
                entry["rainfall_quantity_bases"].append(quantity_basis)
            else:
                # An estimated rainfall depth is not promoted to an observed
                # raw-rainfall bound; keep the record visible but use the
                # forecast precipitation interval instead.
                entry["estimated_rainfall_source_ids"].append(operation_id.strip())
        else:
            if depth is None or quantity_basis == "ESTIMATED":
                entry["has_unquantified_irrigation"] = True
            else:
                entry["irrigation_gross_upper_mm"] += depth
            entry["irrigation_source_ids"].append(operation_id.strip())
            entry["irrigation_quantity_bases"].append(quantity_basis)

    for entry in grouped.values():
        if entry["observed_rainfall_mm"] > 1000:
            raise FarmEvidenceEvaluationError(
                "Combined observed rainfall for one day exceeds 1000 mm."
            )
        entry["net_irrigation_upper_mm"] = (
            taw_max_mm if entry["has_unquantified_irrigation"]
            else min(taw_max_mm, entry["irrigation_gross_upper_mm"])
        )
    return grouped


def _forecast_water_balance_sensitivity(
    collection: dict,
    assessment: dict,
    farm: dict,
    water_balance_input: dict | None,
    operations: list[dict] | None = None,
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

    farm_context = collection.get("farm_context") or {}
    timezone_name = farm_context.get("timezone")
    farm_id = collection.get("farm_id")
    crop_code = collection.get("crop_code")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        return {"status": "DEFERRED", "reason": "FARM_TIMEZONE_UNRESOLVED"}

    records = weather_evidence.get("records")
    if not isinstance(records, list):
        return {"status": "DEFERRED", "reason": "FORECAST_DAILY_RECORDS_UNAVAILABLE"}

    state_date = assessment_day - timedelta(days=1)
    taw_range = None
    initial_range = None
    replay_from_previous_day = False
    operation_bounds = {}
    target_plot_id = (
        water_balance_input.get("plot_id")
        if isinstance(water_balance_input, dict) else None
    )
    source_ids = (
        water_balance_input.get("source_ids")
        if isinstance(water_balance_input, dict) else None
    )

    if (
        isinstance(water_balance_input, dict)
        and water_balance_input.get("continuity_status") == "CONTINUOUS"
        and isinstance(source_ids, list)
        and source_ids
    ):
        try:
            candidate_state_date = date.fromisoformat(
                water_balance_input.get("state_date")
            )
            depletion_value = float(water_balance_input.get("depletion_mm"))
            taw_value = float(water_balance_input.get("total_available_water_mm"))
        except (TypeError, ValueError):
            candidate_state_date = None
            depletion_value = taw_value = None

        if (
            candidate_state_date is not None
            and candidate_state_date.isoformat() == water_balance_input.get("state_date")
            and candidate_state_date in {
                assessment_day,
                assessment_day - timedelta(days=1),
            }
            and math.isfinite(depletion_value)
            and math.isfinite(taw_value)
            and 0 <= depletion_value <= taw_value
            and taw_value > 0
        ):
            try:
                operation_bounds = _operation_bounds_by_local_date(
                    operations or [], farm_id, timezone_name,
                    target_plot_id, taw_value,
                )
            except FarmEvidenceEvaluationError as exc:
                return {
                    "status": "DEFERRED",
                    "reason": "OPERATION_LOG_INVALID",
                    "detail": str(exc),
                }
            if candidate_state_date == assessment_day:
                taw_range = {
                    "min": taw_value,
                    "max": taw_value,
                    "source_ids": source_ids,
                }
                if assessment_day.isoformat() in operation_bounds:
                    # Same-day state ordering is unknown: keep static TAW,
                    # discard the same-day depletion point and replay from a
                    # full prior-day depletion envelope instead.
                    state_date = assessment_day - timedelta(days=1)
                    initial_range = None
                else:
                    state_date = candidate_state_date
                    initial_range = {
                        "state_date": state_date.isoformat(),
                        "min": depletion_value,
                        "max": depletion_value,
                        "source_ids": source_ids,
                    }
            else:
                replay_from_previous_day = True
                state_date = candidate_state_date
                taw_range = {
                    "min": taw_value,
                    "max": taw_value,
                    "source_ids": source_ids,
                }
                initial_range = {
                    "state_date": state_date.isoformat(),
                    "min": depletion_value,
                    "max": depletion_value,
                    "source_ids": source_ids,
                }
    else:
        operation_bounds = {}

    if taw_range is None:
        soil_capacity = evidence.get("soil_capacity_reference")
        envelope = (
            soil_capacity.get("outer_sensitivity_envelope")
            if isinstance(soil_capacity, dict) else None
        )
        if not isinstance(envelope, dict):
            return {"status": "DEFERRED", "reason": "SOIL_CAPACITY_REFERENCE_UNAVAILABLE"}
        lower_taw = envelope.get("lower_taw_mm")
        upper_taw = envelope.get("upper_taw_mm")
        if lower_taw is None or upper_taw is None:
            lower_bound = envelope.get("lower_bound") or {}
            upper_bound = envelope.get("upper_bound") or {}
            quality_conflict_layers = sorted(set(
                (lower_bound.get("quality_conflict_layers") or [])
                + (upper_bound.get("quality_conflict_layers") or [])
                + (soil_capacity.get("quality_conflict_layers") or [])
            ))
            if quality_conflict_layers:
                return {
                    "status": "DEFERRED",
                    "reason": "SOILGRIDS_QUALITY_CONFLICT_IN_REQUIRED_ROOT_DEPTH",
                    "quality_conflict_layers": quality_conflict_layers,
                }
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

    try:
        operation_bounds = _operation_bounds_by_local_date(
            operations or [],
            farm_id,
            timezone_name,
            target_plot_id,
            float(taw_range["max"]),
        )
    except (FarmEvidenceEvaluationError, TypeError, ValueError) as exc:
        return {
            "status": "DEFERRED",
            "reason": "OPERATION_LOG_INVALID",
            "detail": str(exc),
        }

    operation_bounds = {
        day: details
        for day, details in operation_bounds.items()
        if state_date < date.fromisoformat(day) <= assessment_day
    }

    future_records = []
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("date"), str):
            continue
        try:
            record_day = date.fromisoformat(record["date"])
        except ValueError:
            continue
        if record_day > state_date:
            future_records.append(dict(record))
    if not future_records:
        return {"status": "DEFERRED", "reason": "FUTURE_FORECAST_DAYS_UNAVAILABLE"}

    future_dates = {record["date"] for record in future_records}
    required_operation_dates = {
        day for day in operation_bounds
        if state_date < date.fromisoformat(day) <= assessment_day
    }
    if not required_operation_dates.issubset(future_dates):
        return {
            "status": "DEFERRED",
            "reason": "OPERATION_DATE_OUTSIDE_AVAILABLE_FORECAST_WINDOW",
        }

    for record in future_records:
        operation = operation_bounds.get(record["date"])
        if not operation:
            continue
        if operation["has_observed_rainfall"]:
            record["precipitation_sum"] = None
            record["effective_rainfall_bound_mm"] = {
                "min": 0.0,
                "max": operation["observed_rainfall_mm"],
                "source_ids": operation["rainfall_source_ids"],
                "quantity_bases": operation["rainfall_quantity_bases"],
            }
        if operation["estimated_rainfall_source_ids"]:
            record["estimated_rainfall_operation_source_ids_not_used"] = (
                operation["estimated_rainfall_source_ids"]
            )
        if operation["irrigation_source_ids"]:
            record["net_irrigation_bound_mm"] = {
                "min": 0.0,
                "max": operation["net_irrigation_upper_mm"],
                "source_ids": operation["irrigation_source_ids"],
                "quantity_bases": operation["irrigation_quantity_bases"],
            }

    climate_adjusted_kc_context = evidence.get(
        "climate_adjusted_crop_coefficients"
    )
    climate_adjusted_kc_rejection_reason = None
    if isinstance(climate_adjusted_kc_context, dict) and (
        climate_adjusted_kc_context.get("farm_id") != farm_id
        or climate_adjusted_kc_context.get("assessment_date") != assessment_date_text
    ):
        climate_adjusted_kc_context = None
        climate_adjusted_kc_rejection_reason = (
            "CLIMATE_ADJUSTED_KC_FARM_OR_ASSESSMENT_DATE_MISMATCH"
        )

    try:
        result = simulate_forecast_root_zone_sensitivity(
            crop_code=crop_code,
            planting_date_iso=farm_context.get("planting_date_iso"),
            assessment_date=state_date,
            forecast_records=future_records,
            taw_range_mm=taw_range,
            initial_depletion_range_mm=initial_range,
            forecast_source_id="open_meteo_forecast",
            climate_adjusted_crop_coefficients=climate_adjusted_kc_context,
        )
        if climate_adjusted_kc_rejection_reason:
            result["climate_adjusted_kc_context_rejected_reason"] = (
                climate_adjusted_kc_rejection_reason
            )
        result["replayed_from_previous_day_state"] = replay_from_previous_day
        result["operation_log_used_count"] = sum(
            len(item["rainfall_source_ids"]) + len(item["irrigation_source_ids"])
            for item in operation_bounds.values()
        )
        result["estimated_rainfall_operations_not_used_count"] = sum(
            len(item["estimated_rainfall_source_ids"])
            for item in operation_bounds.values()
        )
        result["unlogged_irrigation_cannot_be_inferred"] = True
        return result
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
        operations,
    )
    try:
        historical_root_zone_spinup = assemble_historical_root_zone_spinup(
            collection=collection,
            assessment=assessment,
            farm=farm,
            operations=operations,
        )
    except HistoricalSpinupAssemblyError as exc:
        historical_root_zone_spinup = {
            "status": "DEFERRED",
            "reason": "HISTORICAL_SPINUP_ASSEMBLY_INPUT_INVALID",
            "detail": str(exc),
            "current_state_available": False,
            "operational_recommendation_allowed": False,
            "irrigation_instruction": None,
        }
    return {
        "collection": collection,
        "assessment": assessment,
        "assessment_mapping": mapping,
        "forecast_water_balance": forecast_water_balance,
        "historical_root_zone_spinup": historical_root_zone_spinup,
        "assessment_status": "COMPLETED",
        "operational_recommendation_allowed": False,
    }
