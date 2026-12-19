"""Sub-hourly rainfall and catchment-aware flash-flood screening.

This module computes rainfall metrics from actual half-hour intervals and
requires a cited, locally scoped trigger rule before it can return a trigger.
It does not calculate discharge, inundation depth, velocity or flood probability.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any


class FlashFloodScreeningError(ValueError):
    """Raised when rainfall, catchment or trigger-rule evidence is invalid."""


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FlashFloodScreeningError(f"{label} must be a non-empty string.")
    return value.strip()


def _utc(value: Any, label: str) -> datetime:
    raw = _text(value, label)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FlashFloodScreeningError(f"{label} must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FlashFloodScreeningError(f"{label} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _positive(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise FlashFloodScreeningError(f"{label} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise FlashFloodScreeningError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or result <= 0:
        raise FlashFloodScreeningError(f"{label} must be positive and finite.")
    return result


def assess_flash_flood_screen(
    intervals: list[dict],
    *,
    rainfall_source: dict,
    catchment: dict,
    trigger_rule: dict | None = None,
) -> dict:
    """Screen half-hourly rainfall against a source-backed catchment rule."""
    if not isinstance(rainfall_source, dict):
        raise FlashFloodScreeningError("rainfall_source must be an object.")
    source_id = _text(rainfall_source.get("source_id"), "rainfall_source.source_id")
    product_id = _text(rainfall_source.get("product_id"), "rainfall_source.product_id")
    evidence_class = _text(rainfall_source.get("evidence_class"), "rainfall_source.evidence_class")
    spatial_support = _text(rainfall_source.get("spatial_support"), "rainfall_source.spatial_support")
    source_catchment_id = _text(rainfall_source.get("catchment_id"), "rainfall_source.catchment_id")
    source_run_type = _text(rainfall_source.get("run_type"), "rainfall_source.run_type").upper()
    if source_run_type not in {"EARLY", "LATE", "FINAL"}:
        raise FlashFloodScreeningError("rainfall_source.run_type must be EARLY, LATE or FINAL.")
    if spatial_support != "CATCHMENT_AREAL_MEAN":
        raise FlashFloodScreeningError("Flash-flood screening requires catchment-area mean rainfall, not point sampling.")
    if evidence_class not in {"MEASURED", "MODEL_ESTIMATE", "FORECAST", "REMOTE_SENSING_ESTIMATE"}:
        raise FlashFloodScreeningError("Unsupported rainfall evidence class.")
    if not isinstance(catchment, dict):
        raise FlashFloodScreeningError("catchment must be an object.")
    area = _positive(catchment.get("area_km2"), "catchment.area_km2")
    catchment_id = _text(catchment.get("catchment_id"), "catchment.catchment_id")
    if source_catchment_id != catchment_id:
        raise FlashFloodScreeningError("Rainfall source catchment_id does not match the hydrologic catchment.")
    if not isinstance(intervals, list) or not intervals or len(intervals) > 20000:
        raise FlashFloodScreeningError("intervals must contain 1 to 20000 half-hour records.")
    parsed = []
    previous = None
    insufficient_area_coverage = False
    for index, record in enumerate(intervals):
        if not isinstance(record, dict):
            raise FlashFloodScreeningError(f"intervals[{index}] must be an object.")
        start = _utc(record.get("interval_start_utc"), f"intervals[{index}].interval_start_utc")
        end = _utc(record.get("interval_end_utc"), f"intervals[{index}].interval_end_utc")
        if end - start != timedelta(minutes=30):
            raise FlashFloodScreeningError("Each rainfall record must represent exactly 30 minutes.")
        if previous is not None and start != previous:
            raise FlashFloodScreeningError("Half-hour rainfall intervals must be contiguous; gaps are not interpolated.")
        previous = end
        if record.get("catchment_id") != catchment_id or record.get("spatial_support") != "CATCHMENT_AREAL_MEAN":
            raise FlashFloodScreeningError("Every rainfall interval must match the catchment and declare areal-mean support.")
        if (record.get("source_id") != source_id or record.get("product_id") != product_id
                or str(record.get("run_type", "")).upper() != source_run_type):
            raise FlashFloodScreeningError("IMERG source/product/run type must remain identical across all intervals.")
        coverage = record.get("valid_area_fraction")
        if isinstance(coverage, bool) or not isinstance(coverage, (int, float)) or not math.isfinite(float(coverage)) or not 0 <= coverage <= 1:
            raise FlashFloodScreeningError("valid_area_fraction must be between 0 and 1.")
        if coverage < 0.999:
            insufficient_area_coverage = True
        amount = record.get("precipitation_mm_30min")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(float(amount)) or amount < 0:
            raise FlashFloodScreeningError("precipitation_mm_30min must be a finite non-negative number.")
        parsed.append((start, end, float(amount)))
    intensities = [amount * 2.0 for _, _, amount in parsed]
    total = sum(amount for _, _, amount in parsed)
    maximum_intensity = max(intensities)
    rolling_1h = [
        parsed[i][2] + parsed[i + 1][2]
        for i in range(len(parsed) - 1)
    ]
    rolling_3h = [
        sum(item[2] for item in parsed[i:i + 6])
        for i in range(max(0, len(parsed) - 5))
    ]
    result = {
        "status": "NOT_ASSESSED_NO_LOCAL_TRIGGER_RULE",
        "model_id": "CATCHMENT_AWARE_SUBHOURLY_RAINFALL_SCREEN_V1",
        "rainfall_source": {
            "source_id": source_id,
            "product_id": product_id,
            "evidence_class": evidence_class,
            "spatial_support": spatial_support,
            "catchment_id": source_catchment_id,
            "run_type": source_run_type,
        },
        "catchment": {"catchment_id": catchment_id, "area_km2": area},
        "period": {
            "start_utc": parsed[0][0].isoformat(),
            "end_utc": parsed[-1][1].isoformat(),
            "interval_count": len(parsed),
            "interval_minutes": 30,
        },
        "rainfall_metrics": {
            "period_total_mm": total,
            "maximum_30min_intensity_mm_h": maximum_intensity,
            "maximum_1h_total_mm": max(rolling_1h) if rolling_1h else None,
            "maximum_3h_total_mm": max(rolling_3h) if rolling_3h else None,
        },
        "trigger": None,
        "discharge_m3_s": None,
        "flood_probability": None,
        "inundation_depth_m": None,
        "operational_warning": False,
        "limitations": [
            "IMERG half-hour rainfall is satellite retrieval/model evidence, not a local rain-gauge measurement.",
            "A rainfall trigger must be published or locally validated for the relevant basin, season and duration.",
            "A topographic catchment and rainfall intensity do not provide channel discharge or inundation depth.",
            "Runoff losses, soil infiltration, antecedent wetness, channel geometry, roughness and routing are not inferred.",
            "No warning is issued when the local trigger rule is absent or not applicable.",
        ],
    }
    if insufficient_area_coverage:
        result["status"] = "NOT_ASSESSED_INSUFFICIENT_AREAL_COVERAGE"
        return result
    if trigger_rule is None:
        return result
    if not isinstance(trigger_rule, dict):
        raise FlashFloodScreeningError("trigger_rule must be an object.")
    rule_id = _text(trigger_rule.get("rule_id"), "trigger_rule.rule_id")
    citation = _text(trigger_rule.get("citation"), "trigger_rule.citation")
    rule_source_id = _text(trigger_rule.get("source_id"), "trigger_rule.source_id")
    rule_region = _text(trigger_rule.get("region_code"), "trigger_rule.region_code").upper()
    rule_season = _text(trigger_rule.get("season_code"), "trigger_rule.season_code").upper()
    catchment_region = _text(catchment.get("region_code"), "catchment.region_code").upper()
    catchment_season = _text(catchment.get("season_code"), "catchment.season_code").upper()
    scope = trigger_rule.get("catchment_scope")
    if (not isinstance(scope, list) or catchment_id not in scope
            or catchment_region != rule_region or catchment_season != rule_season):
        result["status"] = "NOT_ASSESSED_RULE_SCOPE_MISMATCH"
        return result
    variable = _text(trigger_rule.get("variable"), "trigger_rule.variable")
    if variable not in {"maximum_30min_intensity_mm_h", "maximum_1h_total_mm", "maximum_3h_total_mm", "period_total_mm"}:
        raise FlashFloodScreeningError("trigger_rule.variable is unsupported.")
    threshold = _positive(trigger_rule.get("threshold"), "trigger_rule.threshold")
    metric = result["rainfall_metrics"][variable]
    if metric is None:
        result["status"] = "NOT_ASSESSED_INSUFFICIENT_DURATION"
        return result
    triggered = metric >= threshold
    result["status"] = "SOURCE_BACKED_RAINFALL_TRIGGER_SCREEN" if triggered else "NO_CONFIGURED_TRIGGER_EXCEEDED"
    result["trigger"] = {
        "rule_id": rule_id,
        "source_id": rule_source_id,
        "region_code": rule_region,
        "season_code": rule_season,
        "variable": variable,
        "observed": metric,
        "threshold": threshold,
        "unit": "mm/h" if variable == "maximum_30min_intensity_mm_h" else "mm",
        "exceeded": triggered,
        "citation": citation,
        "interpretation": "RAIN_FALL_TRIGGER_SCREEN_NOT_FLOOD_PREDICTION",
    }
    return result
