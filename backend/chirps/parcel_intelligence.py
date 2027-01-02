"""Conservative, parcel-scoped agricultural intelligence from persisted evidence.

This module performs descriptive temporal analysis only. It never fetches live
farm data, infers a crop class without a validated model, diagnoses disease,
or authorizes an irrigation instruction.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from itertools import combinations
from statistics import median
import math
from typing import Any

from crop_phenology import CropPhenologyError, resolve_crop_phenology
from irrigation_event_intelligence import build_irrigation_event_intelligence


class ParcelIntelligenceError(ValueError):
    """Raised when persisted parcel evidence is malformed or out of scope."""


MIN_SENTINEL_VALID_PIXELS = 25
MIN_SENTINEL_VALID_FRACTION = 0.25
MIN_TREND_OBSERVATIONS = 3
MIN_TREND_SPAN_DAYS = 30
MIN_DEVIATION_OBSERVATIONS = 6
MIN_DEVIATION_SPAN_DAYS = 90


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _finite(value: Any, *, minimum: float | None = None,
            maximum: float | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    if minimum is not None and result < minimum:
        return None
    if maximum is not None and result > maximum:
        return None
    return result


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        result = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return result if result.isoformat() == value[:10] else None


def _datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _snapshot_sources(row: dict) -> dict:
    result = _mapping(row.get("result"))
    sources = result.get("sources")
    if not isinstance(sources, dict):
        # Older assessment records wrapped the collection result.
        collection = _mapping(result.get("collection"))
        sources = collection.get("sources")
    return sources if isinstance(sources, dict) else {}


def _snapshot_sort_key(row: dict) -> tuple:
    assessment_day = _date(row.get("assessment_date")) or date.min
    completed = _datetime(row.get("completed_at"))
    started = _datetime(row.get("started_at"))
    timestamp = completed or started or datetime.min.replace(tzinfo=timezone.utc)
    return assessment_day, timestamp


def _sentinel_observations(snapshots: list[dict], farm_id: str,
                           plot_id: str, as_of_date: date) -> list[dict]:
    selected: dict[str, dict] = {}
    for row in sorted(snapshots, key=_snapshot_sort_key):
        if str(row.get("farm_id")) != farm_id or str(row.get("plot_id")) != plot_id:
            raise ParcelIntelligenceError("Evidence history contains a different farm or plot.")
        if row.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        source = _mapping(_snapshot_sources(row).get("sentinel2"))
        scene = _mapping(source.get("processed_scene"))
        # The ingestion contract may mirror the processor's
        # USABLE_SURFACE_INDICATORS state at the source level rather than
        # translating it to AVAILABLE. The processed scene is authoritative.
        if scene.get("status") != "USABLE_SURFACE_INDICATORS":
            continue
        acquired = _datetime(scene.get("acquired_at"))
        if acquired is None or acquired.date() > as_of_date:
            continue
        valid_count = scene.get("valid_pixel_count")
        valid_fraction = _finite(scene.get("valid_pixel_fraction"), minimum=0, maximum=1)
        ndvi = _finite(scene.get("ndvi_median"), minimum=-1, maximum=1)
        ndmi = _finite(scene.get("ndmi_median"), minimum=-1, maximum=1)
        if (
            acquired is None
            or isinstance(valid_count, bool)
            or not isinstance(valid_count, int)
            or valid_count < MIN_SENTINEL_VALID_PIXELS
            or valid_fraction is None
            or valid_fraction < MIN_SENTINEL_VALID_FRACTION
            or ndvi is None
            or ndmi is None
        ):
            continue
        item_id = _text(scene.get("item_id")) or acquired.isoformat()
        collected = _datetime(row.get("completed_at")) or _datetime(row.get("started_at"))
        subregion_container = _mapping(scene.get("subregion_summaries"))
        subregion_rows = []
        if (
            subregion_container.get("layout") == "EQUAL_PIXEL_GRID_2X2"
            and subregion_container.get("orientation") == "PROJECTED_RASTER_ROW_COLUMN_NOT_COMPASS"
            and isinstance(subregion_container.get("subregions"), list)
        ):
            for subregion in subregion_container["subregions"]:
                block = _mapping(subregion)
                cell_id = _text(block.get("grid_cell_id"))
                block_valid_count = block.get("valid_pixel_count")
                block_minimum = block.get("minimum_valid_pixels")
                block_fraction = _finite(
                    block.get("valid_pixel_fraction"), minimum=0, maximum=1
                )
                block_ndvi = _finite(block.get("ndvi_median"), minimum=-1, maximum=1)
                block_ndmi = _finite(block.get("ndmi_median"), minimum=-1, maximum=1)
                if (
                    cell_id not in {"R1C1", "R1C2", "R2C1", "R2C2"}
                    or block.get("status") != "USABLE_SUBREGION_INDICATORS"
                    or isinstance(block_valid_count, bool)
                    or not isinstance(block_valid_count, int)
                    or isinstance(block_minimum, bool)
                    or not isinstance(block_minimum, int)
                    or block_minimum < 1
                    or block_valid_count < max(4, block_minimum)
                    or block_fraction is None
                    or block_fraction < MIN_SENTINEL_VALID_FRACTION
                    or block_ndvi is None
                    or block_ndmi is None
                ):
                    continue
                subregion_rows.append({
                    "grid_cell_id": cell_id,
                    "ndvi": block_ndvi,
                    "ndmi": block_ndmi,
                    "valid_pixel_count": block_valid_count,
                    "valid_pixel_fraction": block_fraction,
                    "evidence_class": "DERIVED_PRODUCT",
                })
        candidate = {
            "date": acquired.date().isoformat(),
            "acquired_at": acquired.isoformat().replace("+00:00", "Z"),
            "item_id": item_id,
            "ndvi": ndvi,
            "ndmi": ndmi,
            "valid_pixel_count": valid_count,
            "valid_pixel_fraction": valid_fraction,
            "source_id": "copernicus_sentinel_2_l2a",
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
            "snapshot_id": str(row.get("snapshot_id") or ""),
            "subregions": subregion_rows,
            "_collected_at": collected,
        }
        previous = selected.get(item_id)
        if previous is None or (
            collected is not None
            and (previous["_collected_at"] is None or collected > previous["_collected_at"])
        ):
            selected[item_id] = candidate
    observations = list(selected.values())
    observations.sort(key=lambda item: (item["date"], item["item_id"]))
    for item in observations:
        item.pop("_collected_at", None)
    return observations



def _subregion_temporal_analysis(observations: list[dict]) -> dict:
    """Build independent descriptive time series for each equal-grid subregion."""
    expected_cells = ("R1C1", "R1C2", "R2C1", "R2C2")
    grouped = {cell_id: [] for cell_id in expected_cells}
    for observation in observations:
        for block in observation.get("subregions", []):
            if not isinstance(block, dict):
                continue
            cell_id = block.get("grid_cell_id")
            if cell_id not in grouped:
                continue
            grouped[cell_id].append({
                "date": observation.get("date"),
                "acquired_at": observation.get("acquired_at"),
                "item_id": observation.get("item_id"),
                "ndvi": block.get("ndvi"),
                "ndmi": block.get("ndmi"),
                "valid_pixel_count": block.get("valid_pixel_count"),
                "valid_pixel_fraction": block.get("valid_pixel_fraction"),
                "source_id": "copernicus_sentinel_2_l2a",
                "evidence_class": "DERIVED_PRODUCT",
            })
    regions = []
    for cell_id in expected_cells:
        rows = sorted(grouped[cell_id], key=lambda item: (
            item.get("date") or "", item.get("item_id") or ""
        ))
        ndvi_trend = _trend(rows, "ndvi")
        ndmi_trend = _trend(rows, "ndmi")
        regions.append({
            "grid_cell_id": cell_id,
            "status": (
                "SUBREGION_TEMPORAL_TRENDS_AVAILABLE"
                if ndvi_trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
                or ndmi_trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
                else "INSUFFICIENT_SUBREGION_HISTORY"
            ),
            "observations": rows,
            "ndvi_trend": ndvi_trend,
            "ndmi_trend": ndmi_trend,
        })
    usable_regions = sum(
        item["status"] == "SUBREGION_TEMPORAL_TRENDS_AVAILABLE"
        for item in regions
    )
    has_spatial_rows = any(grouped.values())
    return {
        "status": (
            "SUBREGION_TEMPORAL_ANALYSIS_AVAILABLE"
            if usable_regions
            else "SUBREGION_OBSERVATIONS_AVAILABLE"
            if has_spatial_rows
            else "NOT_ASSESSED"
        ),
        "layout": "EQUAL_PIXEL_GRID_2X2",
        "orientation": "PROJECTED_RASTER_ROW_COLUMN_NOT_COMPASS",
        "subregion_count": 4,
        "usable_temporal_subregion_count": usable_regions,
        "regions": regions,
        "trend_minimum": {
            "distinct_dates": MIN_TREND_OBSERVATIONS,
            "span_days": MIN_TREND_SPAN_DAYS,
        },
        "missing_values_interpolated": False,
        "scenes_averaged_within_date": False,
        "interpretation": (
            "Each series describes a fixed row/column block of the projected raster grid. "
            "These are not surveyed management zones, compass directions or calibrated stress classes."
        ),
        "evidence_class": "DERIVED_PRODUCT",
        "crop_stress_diagnosis": False,
        "root_zone_moisture_inferred": False,
        "irrigation_recommendation_allowed": False,
    }

def _theil_sen_slope(observations: list[dict], key: str) -> float | None:
    slopes = []
    for left, right in combinations(observations, 2):
        left_day = _date(left.get("date"))
        right_day = _date(right.get("date"))
        left_value = _finite(left.get(key))
        right_value = _finite(right.get(key))
        if left_day is None or right_day is None or left_value is None or right_value is None:
            continue
        days = (right_day - left_day).days
        if days <= 0:
            continue
        slopes.append((right_value - left_value) / days)
    return median(slopes) if slopes else None


def _one_observation_per_date(observations: list[dict], key: str) -> list[dict]:
    """Select one best-supported observation per calendar date without averaging scenes."""
    selected: dict[str, dict] = {}
    scores: dict[str, tuple] = {}
    for item in observations:
        day = _date(item.get("date"))
        value = _finite(item.get(key))
        if day is None or value is None:
            continue
        day_key = day.isoformat()
        pixel_fraction = _finite(item.get("valid_pixel_fraction"), minimum=0, maximum=1)
        pixel_count = item.get("valid_pixel_count")
        if isinstance(pixel_count, bool) or not isinstance(pixel_count, int):
            pixel_count = 0
        acquired = _text(item.get("acquired_at")) or ""
        item_id = _text(item.get("item_id")) or ""
        score = (
            pixel_fraction if pixel_fraction is not None else -1.0,
            pixel_count,
            acquired,
            item_id,
        )
        if day_key not in scores or score > scores[day_key]:
            selected[day_key] = item
            scores[day_key] = score
    return [selected[key] for key in sorted(selected)]


def _trend(observations: list[dict], key: str) -> dict:
    valid = _one_observation_per_date(observations, key)
    if not valid:
        return {
            "status": "NOT_ASSESSED",
            "reason": "NO_VALID_OBSERVATIONS",
            "observation_count": 0,
            "slope_per_day": None,
            "direction": None,
        }
    valid.sort(key=lambda item: item["date"])
    span_days = (_date(valid[-1]["date"]) - _date(valid[0]["date"])).days
    values = [_finite(item[key]) for item in valid]
    base = {
        "observation_count": len(valid),
        "span_days": span_days,
        "first_date": valid[0]["date"],
        "last_date": valid[-1]["date"],
        "first_value": values[0],
        "last_value": values[-1],
        "minimum_value": min(values),
        "maximum_value": max(values),
        "median_value": median(values),
        "slope_per_day": None,
        "direction": None,
        "slope_method": "THEIL_SEN_MEDIAN_PAIRWISE_SLOPE",
    }
    if len(valid) < MIN_TREND_OBSERVATIONS:
        return {
            "status": "INSUFFICIENT_OBSERVATIONS",
            "reason": "AT_LEAST_THREE_DISTINCT_DATES_WITH_VALID_SCENES_ARE_REQUIRED",
            **base,
        }
    if span_days < MIN_TREND_SPAN_DAYS:
        return {
            "status": "INSUFFICIENT_TIME_SPAN",
            "reason": "OBSERVATIONS_MUST_SPAN_AT_LEAST_THIRTY_DAYS",
            **base,
        }
    slope = _theil_sen_slope(valid, key)
    direction = (
        "INCREASING" if slope is not None and slope > 0
        else "DECREASING" if slope is not None and slope < 0
        else "NO_DIRECTION"
    )
    return {
        "status": "DESCRIPTIVE_TREND_AVAILABLE",
        "reason": None,
        **base,
        "slope_per_day": slope,
        "direction": direction,
        "interpretation": (
            "Direction and slope describe this surface index only. "
            "They are not a calibrated crop-health score, diagnosis, "
            "root-zone moisture estimate, or irrigation trigger."
        ),
    }


def _historical_deviation_screen(observations: list[dict], key: str) -> dict:
    """Describe the latest surface-index departure from this plot's own history.

    This is deliberately not a health score, stress threshold, anomaly
    probability, seasonal normalization or crop diagnosis.
    """
    valid = _one_observation_per_date(observations, key)
    if not valid:
        return {
            "status": "NOT_ASSESSED",
            "reason": "NO_VALID_HISTORICAL_OBSERVATIONS",
            "latest_value": None,
            "prior_median": None,
            "absolute_departure": None,
            "robust_mad_units": None,
        }

    latest = valid[-1]
    prior = valid[:-1]
    span_days = (
        (_date(valid[-1]["date"]) - _date(valid[0]["date"])).days
        if len(valid) >= 2 else 0
    )
    latest_value = _finite(latest.get(key))
    prior_values = [_finite(item.get(key)) for item in prior]
    if (
        len(valid) < MIN_DEVIATION_OBSERVATIONS
        or span_days < MIN_DEVIATION_SPAN_DAYS
    ):
        return {
            "status": "INSUFFICIENT_HISTORICAL_BASELINE",
            "reason": (
                "REQUIRES_SIX_DISTINCT_DATES_OVER_AT_LEAST_NINETY_DAYS"
            ),
            "observation_count": len(valid),
            "span_days": span_days,
            "latest_date": latest["date"],
            "latest_value": latest_value,
            "prior_median": median(prior_values) if prior_values else None,
            "absolute_departure": (
                latest_value - median(prior_values) if prior_values else None
            ),
            "baseline_median_absolute_deviation": None,
            "robust_mad_units": None,
            "standardization_status": "NOT_ASSESSED",
            "probability": None,
            "health_class": None,
            "diagnosis": False,
        }

    baseline = median(prior_values)
    deviations = [abs(value - baseline) for value in prior_values]
    mad = median(deviations)
    departure = latest_value - baseline
    standardized = (
        0.67448975 * departure / mad
        if mad > 0 else None
    )
    return {
        "status": "DESCRIPTIVE_HISTORICAL_DEVIATION_AVAILABLE",
        "reason": None,
        "observation_count": len(valid),
        "baseline_observation_count": len(prior_values),
        "span_days": span_days,
        "latest_date": latest["date"],
        "latest_value": latest_value,
        "prior_median": baseline,
        "absolute_departure": departure,
        "baseline_median_absolute_deviation": mad,
        "robust_mad_units": standardized,
        "standardization_status": (
            "AVAILABLE" if standardized is not None
            else "BASELINE_VARIABILITY_TOO_LOW_TO_STANDARDIZE"
        ),
        "baseline_method": "MEDIAN_OF_PRIOR_PLOT_OBSERVATIONS",
        "interpretation": (
            "Descriptive comparison with this plot's prior observations only. "
            "Not a calibrated crop-health score, stress threshold, anomaly "
            "probability, seasonal adjustment or disease diagnosis."
        ),
        "probability": None,
        "health_class": None,
        "diagnosis": False,
    }



def _sentinel1_observations(snapshots: list[dict], farm_id: str,
                            plot_id: str, as_of_date: date) -> list[dict]:
    selected: dict[str, dict] = {}
    for row in sorted(snapshots, key=_snapshot_sort_key):
        if str(row.get("farm_id")) != farm_id or str(row.get("plot_id")) != plot_id:
            raise ParcelIntelligenceError("Evidence history contains a different farm or plot.")
        if row.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        source = _mapping(_snapshot_sources(row).get("sentinel1"))
        scene = _mapping(source.get("processed_scene"))
        metadata = _mapping(source.get("scene_metadata"))
        if scene.get("status") != "USABLE_TERRAIN_CORRECTED_BACKSCATTER":
            continue
        acquired = _datetime(metadata.get("acquired_at"))
        if acquired is None or acquired.date() > as_of_date:
            continue
        valid_count = scene.get("valid_pixel_count")
        valid_fraction = _finite(scene.get("valid_pixel_fraction"), minimum=0, maximum=1)
        vv = _finite(scene.get("gamma0_vv_db_median"), minimum=-80, maximum=20)
        vh = _finite(scene.get("gamma0_vh_db_median"), minimum=-80, maximum=20)
        if (
            isinstance(valid_count, bool) or not isinstance(valid_count, int)
            or valid_count < MIN_SENTINEL_VALID_PIXELS
            or valid_fraction is None or valid_fraction < MIN_SENTINEL_VALID_FRACTION
            or vv is None or vh is None
        ):
            continue
        item_id = _text(metadata.get("item_id")) or acquired.isoformat()
        collected = _datetime(row.get("completed_at")) or _datetime(row.get("started_at"))
        candidate = {
            "date": acquired.date().isoformat(),
            "acquired_at": acquired.isoformat().replace("+00:00", "Z"),
            "item_id": item_id,
            "gamma0_vv_db_median": vv,
            "gamma0_vh_db_median": vh,
            "valid_pixel_count": valid_count,
            "valid_pixel_fraction": valid_fraction,
            "source_id": "copernicus_sentinel_1_grd_gamma0_terrain",
            "evidence_class": "DERIVED_PRODUCT",
            "_collected_at": collected,
        }
        previous = selected.get(item_id)
        if previous is None or (
            collected is not None
            and (previous["_collected_at"] is None or collected > previous["_collected_at"])
        ):
            selected[item_id] = candidate
    observations = list(selected.values())
    observations.sort(key=lambda item: (item["date"], item["item_id"]))
    for item in observations:
        item.pop("_collected_at", None)
    return observations


def _wapor_observations(snapshots: list[dict], farm_id: str,
                        plot_id: str, as_of_date: date) -> list[dict]:
    selected: dict[tuple[str, str], dict] = {}
    for row in sorted(snapshots, key=_snapshot_sort_key):
        if str(row.get("farm_id")) != farm_id or str(row.get("plot_id")) != plot_id:
            raise ParcelIntelligenceError("Evidence history contains a different farm or plot.")
        if row.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        source = _mapping(_snapshot_sources(row).get("wapor"))
        if source.get("status") not in {"AVAILABLE", "PARTIAL"}:
            continue
        summary = _mapping(source.get("polygon_summary"))
        mapset = _text(summary.get("mapset_code"))
        period_end = _date(_mapping(summary.get("temporal_support")).get("end_date"))
        if (
            mapset not in {"L1-RSM-D", "L2-RSM-D"}
            or summary.get("variable") != "RSM"
            or period_end is None
        ):
            continue
        stats = _mapping(summary.get("statistics"))
        raw_mean = _finite(stats.get("mean"))
        unit = _text(summary.get("unit"))
        scale = _finite(summary.get("scale_factor"))
        count = summary.get("valid_pixel_count")
        valid_fraction = _finite(summary.get("valid_pixel_fraction"), minimum=0, maximum=1)
        coverage = _finite(summary.get("geometry_coverage_fraction"), minimum=0, maximum=1)
        if (
            raw_mean is None or unit is None or scale is None or scale == 0
            or unit.lower() not in {"%", "percent", "percentage", "1", "-", "fraction", "dimensionless"}
            or period_end > as_of_date
            or isinstance(count, bool) or not isinstance(count, int) or count < 3
            or valid_fraction is None or valid_fraction < 0.5
            or coverage is None or coverage < 0.9
            or summary.get("quality_status") != "SPATIAL_SUPPORT_AVAILABLE"
            or summary.get("not_direct_root_zone_measurement") is not True
        ):
            continue
        normalized_unit = unit.lower()
        if 0 <= raw_mean <= 1:
            relative_percent = raw_mean * 100
            normalization = "NORMALIZED_FRACTION_MULTIPLIED_BY_100"
        elif normalized_unit in {"%", "percent", "percentage"} and scale == 1 and 1 < raw_mean <= 100:
            relative_percent = raw_mean
            normalization = "PUBLISHED_PERCENT_IDENTITY_SCALE"
        else:
            continue
        source_id = (
            "fao_wapor_v3_l1" if mapset.startswith("L1-")
            else "fao_wapor_v3_l2"
        )
        if summary.get("source_id") != source_id:
            continue
        collected = _datetime(row.get("completed_at")) or _datetime(row.get("started_at"))
        candidate = {
            "date": period_end.isoformat(),
            "value_percent": relative_percent,
            "unit": "relative_percent",
            "source_id": source_id,
            "dataset": "FAO WaPOR v3 dekadal RSM",
            "mapset_code": mapset,
            "spatial_resolution_m": 300 if mapset.startswith("L1-") else 100,
            "valid_pixel_count": count,
            "valid_pixel_fraction": valid_fraction,
            "geometry_coverage_fraction": coverage,
            "normalization": normalization,
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
            "not_direct_root_zone_measurement": True,
            "snapshot_id": str(row.get("snapshot_id") or ""),
            "_collected_at": collected,
        }
        key = (source_id, period_end.isoformat())
        previous = selected.get(key)
        if previous is None or (
            collected is not None
            and (previous["_collected_at"] is None or collected > previous["_collected_at"])
        ):
            selected[key] = candidate
    observations = list(selected.values())
    observations.sort(key=lambda item: (item["date"], item["source_id"]))
    for item in observations:
        item.pop("_collected_at", None)
    return observations


def _daily_series(snapshots: list[dict], farm_id: str, plot_id: str,
                  source_name: str, expected_source_id: str,
                  fields: dict[str, tuple[str, str]]) -> dict[str, list[dict]]:
    """Extract separate daily variables from one explicitly identified provider product."""
    values: dict[str, dict[tuple[str, str], dict]] = {
        name: {} for name in fields
    }
    for row in sorted(snapshots, key=_snapshot_sort_key):
        if str(row.get("farm_id")) != farm_id or str(row.get("plot_id")) != plot_id:
            raise ParcelIntelligenceError("Evidence history contains a different farm or plot.")
        if row.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        source = _mapping(_snapshot_sources(row).get(source_name))
        if source.get("status") not in {"AVAILABLE", "PARTIAL"}:
            continue
        evidence = _mapping(source.get("evidence"))
        if evidence.get("source_id") != expected_source_id:
            continue
        records = evidence.get("records")
        if not isinstance(records, list):
            continue
        collected = _datetime(row.get("completed_at")) or _datetime(row.get("started_at"))
        for record in records:
            if not isinstance(record, dict):
                continue
            record_day = _date(record.get("date"))
            if record_day is None:
                continue
            for output_name, (input_name, unit) in fields.items():
                value = _finite(record.get(input_name))
                if value is None:
                    continue
                # Precipitation stays raw precipitation; no effective-rainfall conversion.
                key = (record_day.isoformat(), expected_source_id)
                candidate = {
                    "date": record_day.isoformat(),
                    "value": value,
                    "unit": unit,
                    "source_id": expected_source_id,
                    "evidence_class": (
                        "FORECAST" if source_name == "weather" else "MODEL_ESTIMATE"
                    ),
                    "snapshot_id": str(row.get("snapshot_id") or ""),
                    "_collected_at": collected,
                }
                previous = values[output_name].get(key)
                if previous is None or (
                    collected is not None
                    and (previous["_collected_at"] is None or collected > previous["_collected_at"])
                ):
                    values[output_name][key] = candidate

    result = {}
    for name, items in values.items():
        observations = list(items.values())
        observations.sort(key=lambda item: item["date"])
        for item in observations:
            item.pop("_collected_at", None)
        result[name] = observations
    return result


def _crop_phenology_reference(crop_code: str | None, planting_date: Any,
                              as_of_date: date) -> dict:
    if not crop_code:
        return {
            "status": "NOT_ASSESSED",
            "reason": "PLOT_CROP_NOT_SELECTED",
            "is_observed_stage": False,
        }
    planting_iso = _date(planting_date)
    try:
        result = resolve_crop_phenology(
            crop_code,
            planting_iso.isoformat() if planting_iso else None,
            as_of_date,
        )
    except (CropPhenologyError, ValueError):
        return {
            "status": "REFERENCE_UNAVAILABLE",
            "reason": "CROP_PHENOLOGY_REFERENCE_NOT_AVAILABLE_OR_INVALID",
            "crop_code": crop_code,
            "is_observed_stage": False,
        }
    return {
        "status": result.get("status", "REFERENCE_UNAVAILABLE"),
        "reason": result.get("reason"),
        "crop_code": crop_code,
        "planting_date": planting_iso.isoformat() if planting_iso else None,
        "resolved_stage_code": result.get("resolved_stage_code"),
        "possible_stages": result.get("possible_stages") or [],
        "stage_window": result.get("stage_window"),
        "reference_scenarios": result.get("reference_scenarios") or [],
        "evidence_class": "HISTORICAL_REFERENCE",
        "is_observed_stage": False,
        "operational_use_allowed": False,
        "limitations": [
            "Stage is a reference estimate derived from the recorded planting date and published duration scenarios.",
            "It is not a direct observation of the crop and is not locally validated for this plot.",
        ],
    }


def _root_zone_context(assessments: list[dict]) -> dict:
    """Expose persisted root-zone model outputs with their true temporal scope."""
    def numeric_range(value: Any) -> dict | None:
        if not isinstance(value, dict):
            return None
        low = value.get("minimum", value.get("min"))
        high = value.get("maximum", value.get("max"))
        if isinstance(low, bool) or isinstance(high, bool):
            return None
        try:
            low_value, high_value = float(low), float(high)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(low_value) or not math.isfinite(high_value):
            return None
        if low_value < 0 or high_value < low_value:
            return None
        return {"minimum": low_value, "maximum": high_value}

    def source_ids(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return sorted({item.strip() for item in value if isinstance(item, str) and item.strip()})

    def daily_forecast_summary(value: Any) -> list[dict]:
        if not isinstance(value, list):
            return []
        summaries = []
        for item in value[:10]:
            if not isinstance(item, dict):
                continue
            row = {
                "date": item.get("date") if isinstance(item.get("date"), str) else None,
                "status": item.get("status") if isinstance(item.get("status"), str) else "NOT_ASSESSED",
                "depletion_range_mm": numeric_range(item.get("depletion_range_mm")),
                "readily_available_water_range_mm": numeric_range(
                    item.get("readily_available_water_range_mm")
                ),
                "potential_crop_et_range_mm": numeric_range(item.get("potential_crop_et_range_mm")),
                "effective_rainfall_bound_mm": numeric_range(item.get("effective_rainfall_bound_mm")),
                "net_irrigation_bound_mm": numeric_range(item.get("net_irrigation_bound_mm")),
            }
            summaries.append(row)
        return summaries

    ordered = sorted(
        [row for row in assessments if isinstance(row, dict)],
        key=lambda row: (
            _date(row.get("assessment_date")) or date.min,
            _datetime(row.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )
    for row in ordered:
        if row.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        result = _mapping(row.get("result"))
        assessment = _mapping(result.get("assessment"))
        evidence = _mapping(assessment.get("evidence"))
        balance = _mapping(evidence.get("root_zone_water_balance"))
        forecast = _mapping(result.get("forecast_water_balance"))
        spinup = _mapping(result.get("historical_root_zone_spinup"))
        replay = _mapping(spinup.get("replay"))
        historical_depletion = numeric_range(replay.get("current_depletion_range_mm"))
        historical_taw = numeric_range(replay.get("current_total_available_water_range_mm"))
        forecast_daily = daily_forecast_summary(forecast.get("daily"))
        uncovered_dates = [
            item for item in spinup.get("uncovered_recent_dates", [])
            if isinstance(item, str)
        ] if isinstance(spinup.get("uncovered_recent_dates"), list) else []
        return {
            "status": "ASSESSMENT_HISTORY_AVAILABLE",
            "assessment_date": _date(row.get("assessment_date")).isoformat()
            if _date(row.get("assessment_date")) else None,
            "water_balance": {
                "available": balance.get("available") is True,
                "status": balance.get("status", "NOT_ASSESSED"),
                "reason": balance.get("reason"),
                "state_date": balance.get("state_date"),
                "depletion_fraction_of_taw": balance.get("depletion_fraction_of_taw"),
                "continuity_status": balance.get("continuity_status"),
                "source_type": "PERSISTED_ASSESSMENT_CONTEXT",
            },
            "forecast_sensitivity": {
                "status": forecast.get("status", "NOT_ASSESSED"),
                "evidence_class": "FORECAST" if forecast_daily else None,
                "model_version": forecast.get("model_version"),
                "source_id": forecast.get("forecast_source_id"),
                "scenario_count": forecast.get("scenario_count"),
                "valid_scenario_count": forecast.get("valid_scenario_count"),
                "excluded_scenario_count": forecast.get("excluded_scenario_count"),
                "range_semantics": forecast.get("range_semantics"),
                "scenario_semantics": forecast.get("scenario_semantics"),
                "initial_state_range_supplied": forecast.get("initial_state_range_supplied") is True,
                "initial_depletion_range_mm": numeric_range(
                    forecast.get("initial_depletion_range_mm")
                ),
                "total_available_water_range_mm": numeric_range(
                    forecast.get("total_available_water_range_mm")
                ),
                "daily": forecast_daily,
                "sensitivity_is_probability": False,
                "confidence_interval_claimed": False,
                "operational_recommendation_allowed": False,
            },
            "historical_spinup": {
                "status": spinup.get("status", "NOT_ASSESSED"),
                "evidence_class": (
                    "ESTIMATED"
                    if replay and str(spinup.get("status", "")).startswith("HISTORICAL_REPLAY_COMPLETE")
                    else None
                ),
                "source_id": spinup.get("historical_source_id"),
                "historical_end_date": spinup.get("historical_end_date"),
                "assessment_date": spinup.get("assessment_date"),
                "uncovered_recent_dates": uncovered_dates,
                "uncovered_recent_day_count": len(uncovered_dates),
                "current_state_available": spinup.get("current_state_available") is True,
                "initial_state_known": spinup.get("initial_state_known") is True,
                "irrigation_log_completeness_verified": (
                    spinup.get("irrigation_log_completeness_verified") is True
                ),
                "replay": {
                    "method": replay.get("method"),
                    "crop_code": replay.get("crop_code"),
                    "planting_date": replay.get("planting_date"),
                    "state_date": replay.get("state_date"),
                    "day_count": replay.get("day_count"),
                    "initial_depletion_range_mm": numeric_range(
                        replay.get("initial_depletion_range_mm")
                    ),
                    "terminal_depletion_range_mm": historical_depletion,
                    "terminal_total_available_water_range_mm": historical_taw,
                    "interval_semantics": replay.get("interval_semantics"),
                    "source_ids_used": source_ids(replay.get("source_ids_used")),
                } if replay else None,
                "operational_recommendation_allowed": False,
                "irrigation_instruction": None,
            },
            "soil_salinity": {
                "status": "NOT_ASSESSED",
                "reason": "NO_SALINITY_RETRIEVAL_OR_MULTI_SOURCE_SALINITY_MODEL_IN_THIS_PHASE_2_VIEW",
                "electrical_conductivity_estimated": False,
            },
            "water_productivity": {
                "status": "NOT_ASSESSED",
                "reason": "NO_ALIGNED_ETA_BIOMASS_OR_YIELD_SERIES_IN_THIS_PHASE_2_VIEW",
            },
            "limitations": [
                "Historical replay is an ESTIMATED reconstruction ending on the last available source date; it is not automatically a measurement of the assessment-day root-zone state.",
                "Forecast ranges summarize tested low/high corner scenarios only; they are not probabilities, confidence intervals, or guaranteed bounds over the full parameter space.",
                "SoilGrids-derived capacity is a soil reference estimate and is not a direct observation of current root-zone water.",
                "The parcel endpoint does not calculate salinity, electrical conductivity, or water productivity.",
                "No irrigation quantity or pump runtime is provided by this endpoint.",
            ],
            "operational_recommendation_allowed": False,
        }
    return {
        "status": "NOT_ASSESSED",
        "reason": "NO_PERSISTED_ASSESSMENT_WITH_ROOT_ZONE_CONTEXT",
        "water_balance": {"available": False, "status": "NOT_ASSESSED"},
        "forecast_sensitivity": {
            "status": "NOT_ASSESSED",
            "sensitivity_is_probability": False,
            "confidence_interval_claimed": False,
            "operational_recommendation_allowed": False,
        },
        "historical_spinup": {
            "status": "NOT_ASSESSED",
            "current_state_available": False,
            "replay": None,
            "operational_recommendation_allowed": False,
        },
        "soil_salinity": {"status": "NOT_ASSESSED", "electrical_conductivity_estimated": False},
        "water_productivity": {"status": "NOT_ASSESSED"},
        "operational_recommendation_allowed": False,
    }


def build_parcel_intelligence(
    *,
    farm: dict,
    plot: dict,
    snapshots: list[dict],
    assessments: list[dict] | None = None,
    as_of_date: date | None = None,
    operations: list[dict] | None = None,
) -> dict:
    """Build a descriptive temporal intelligence view from existing owner-scoped records."""
    if not isinstance(farm, dict) or not isinstance(plot, dict):
        raise ParcelIntelligenceError("Farm and plot records are required.")
    farm_id = str(farm.get("farm_id") or "")
    plot_id = str(plot.get("plot_id") or "")
    if not farm_id or not plot_id:
        raise ParcelIntelligenceError("Farm and plot identifiers are required.")
    if not isinstance(snapshots, list):
        raise ParcelIntelligenceError("Evidence snapshots must be a list.")
    if len(snapshots) > 50:
        raise ParcelIntelligenceError("At most 50 evidence snapshots can be analyzed.")
    reference_day = as_of_date or datetime.now(timezone.utc).date()
    if not isinstance(reference_day, date) or isinstance(reference_day, datetime):
        raise ParcelIntelligenceError("as_of_date must be a calendar date.")

    if assessments is not None and not isinstance(assessments, list):
        raise ParcelIntelligenceError("Persisted assessments must be a list.")
    assessment_evidence_records = []
    for assessment in assessments or []:
        if not isinstance(assessment, dict):
            continue
        if assessment.get("status") not in {"COMPLETE", "PARTIAL"}:
            continue
        if (
            str(assessment.get("farm_id")) != farm_id
            or str(assessment.get("plot_id")) != plot_id
        ):
            raise ParcelIntelligenceError(
                "Assessment history contains a different farm or plot."
            )
        assessment_result = _mapping(assessment.get("result"))
        collection = _mapping(assessment_result.get("collection"))
        if not isinstance(collection.get("sources"), dict):
            continue
        created_at = assessment.get("created_at")
        assessment_evidence_records.append({
            "farm_id": assessment.get("farm_id"),
            "plot_id": assessment.get("plot_id"),
            "snapshot_id": f"assessment-{assessment.get('assessment_id') or assessment.get('request_id') or ''}",
            "assessment_date": assessment.get("assessment_date"),
            "status": assessment.get("status"),
            "started_at": created_at,
            "completed_at": created_at,
            "result": assessment_result,
            "evidence_record_type": "LEGACY_PERSISTED_ASSESSMENT_COLLECTION",
        })

    valid_snapshots = [
        row for row in list(snapshots) + assessment_evidence_records
        if isinstance(row, dict) and row.get("status") in {"COMPLETE", "PARTIAL"}
    ]
    for row in valid_snapshots:
        if str(row.get("farm_id")) != farm_id or str(row.get("plot_id")) != plot_id:
            raise ParcelIntelligenceError("Evidence history contains a different farm or plot.")

    sentinel = _sentinel_observations(valid_snapshots, farm_id, plot_id, reference_day)
    sentinel1 = _sentinel1_observations(valid_snapshots, farm_id, plot_id, reference_day)
    sentinel_ndvi = _trend(sentinel, "ndvi")
    sentinel_ndmi = _trend(sentinel, "ndmi")
    sentinel_ndvi_deviation = _historical_deviation_screen(sentinel, "ndvi")
    sentinel_ndmi_deviation = _historical_deviation_screen(sentinel, "ndmi")
    spatial_subregions = _subregion_temporal_analysis(sentinel)
    wapor = _wapor_observations(valid_snapshots, farm_id, plot_id, reference_day)
    wapor_l1 = [item for item in wapor if item.get("mapset_code") == "L1-RSM-D"]
    wapor_l2 = [item for item in wapor if item.get("mapset_code") == "L2-RSM-D"]
    wapor_rsm_trends = {
        "L1-RSM-D": _trend(wapor_l1, "value_percent"),
        "L2-RSM-D": _trend(wapor_l2, "value_percent"),
    }

    forecast = _daily_series(
        valid_snapshots, farm_id, plot_id, "weather", "open_meteo_forecast",
        {
            "et0_reference": ("et0_fao_evapotranspiration", "mm/day"),
            "raw_precipitation": ("precipitation_sum", "mm/day"),
        },
    )
    historical = _daily_series(
        valid_snapshots, farm_id, plot_id, "historical_weather",
        "open_meteo_era5_seamless_reanalysis",
        {
            "et0_reference": ("et0_fao_evapotranspiration", "mm/day"),
            "raw_precipitation": ("precipitation_sum", "mm/day"),
        },
    )

    historical_et0_trend = _trend(historical["et0_reference"], "value")
    historical_precipitation_count = len(historical["raw_precipitation"])
    irrigation_event_intelligence = build_irrigation_event_intelligence(
        plot_id=plot_id,
        sentinel1_observations=sentinel1,
        sentinel2_observations=sentinel,
        historical_precipitation=historical["raw_precipitation"],
        historical_et0=historical["et0_reference"],
        operations=operations or [],
    )

    crop_code = _text(plot.get("crop_code"))
    planting_date = plot.get("planting_date")
    phenology = _crop_phenology_reference(crop_code, planting_date, reference_day)
    root_zone = _root_zone_context(assessments or [])
    all_snapshot_dates = [
        _date(row.get("assessment_date"))
        for row in valid_snapshots
        if _date(row.get("assessment_date")) is not None
    ]
    latest_observation_date = max(
        [_date(item.get("date")) for item in sentinel + wapor if _date(item.get("date"))]
        or [None]
    )
    age_days = (
        (reference_day - latest_observation_date).days
        if latest_observation_date is not None else None
    )
    vegetation_status = (
        "SURFACE_TEMPORAL_INDICATORS_AVAILABLE"
        if sentinel_ndvi["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
        or sentinel_ndmi["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
        else "INSUFFICIENT_SURFACE_TEMPORAL_EVIDENCE"
    )
    has_temporal_evidence = (
        vegetation_status == "SURFACE_TEMPORAL_INDICATORS_AVAILABLE"
        or any(
            trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
            for trend in wapor_rsm_trends.values()
        )
        or historical_et0_trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
    )
    data_status = (
        "TEMPORAL_INDICATORS_AVAILABLE" if has_temporal_evidence
        else "INSUFFICIENT_TEMPORAL_EVIDENCE"
    )
    if not valid_snapshots:
        data_status = "NO_COMPLETED_EVIDENCE_HISTORY"

    if vegetation_status == "SURFACE_TEMPORAL_INDICATORS_AVAILABLE":
        summary = (
            "تتوفر مؤشرات نباتية من صور فضائية في تواريخ متعددة. يعرض النظام اتجاهها وصفياً؛ "
            "ولا يثبت ذلك سبب التغير أو يشخّص مرضاً أو يقيس رطوبة الجذور."
        )
    elif any(
        trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE"
        for trend in wapor_rsm_trends.values()
    ):
        summary = (
            "تتوفر سلسلة زمنية لمؤشر WaPOR النسبي. يعرض النظام اتجاه المؤشر فقط؛ "
            "ولا يمثل ذلك قياساً حجمياً لرطوبة التربة أو قراءة مباشرة لمنطقة الجذور."
        )
    elif historical_et0_trend["status"] == "DESCRIPTIVE_TREND_AVAILABLE":
        summary = (
            "تتوفر سجلات مناخية تاريخية من إعادة التحليل. يعرض النظام سياقها الزمني فقط؛ "
            "ولا تمثل قياساً لمحطة داخل المزرعة أو احتياجاً مائياً مباشراً للمحصول."
        )
    else:
        summary = (
            "لا تتوفر حالياً سلاسل زمنية كافية لإظهار اتجاه موثوق لهذه القطعة. "
            "تبقى الحالة غير مُقيّمة بدلاً من تخمينها."
        )

    return {
        "schema_version": "ROOTPULSE_PARCEL_INTELLIGENCE_V1",
        "farm_id": farm_id,
        "plot_id": plot_id,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "as_of_date": reference_day.isoformat(),
        "status": data_status,
        "farmer_summary_ar": summary,
        "crop_context": {
            "crop_code": crop_code,
            "status": "FARMER_REPORTED_OR_SELECTED" if crop_code else "NOT_PROVIDED",
            "crop_inference": {
                "status": "NOT_ASSESSED",
                "reason": "NO_VALIDATED_LOCAL_CROP_CLASSIFIER_AND_HOLDOUT_LABELLED_DATA",
                "probability": None,
                "cultivar_inference": "NOT_ASSESSED",
            },
            "phenology_reference": phenology,
        },
        "vegetation_change_screen": {
            "status": vegetation_status,
            "ndvi": sentinel_ndvi,
            "ndmi": sentinel_ndmi,
            "ndvi_historical_deviation": sentinel_ndvi_deviation,
            "ndmi_historical_deviation": sentinel_ndmi_deviation,
            "diagnosis": False,
            "disease_probability": None,
            "root_zone_moisture_inferred_from_indices": False,
            "limitations": [
                "NDVI and NDMI are surface spectral indicators, not a crop-disease diagnosis.",
                "Season, harvest, crop type, canopy structure, soil background, irrigation and image quality can all affect the indices.",
                "Theil-Sen direction is descriptive and is not a calibrated health class or significance test.",
            ],
        },
        "time_series": {
            "sentinel2_surface_indicators": {
                "source_id": "copernicus_sentinel_2_l2a",
                "observations": sentinel,
                "missing_months_interpolated": False,
                "cross_scene_averaging_performed": False,
            },
            "sentinel2_spatial_subregions": spatial_subregions,
            "sentinel1_terrain_corrected_backscatter": {
                "source_id": "copernicus_sentinel_1_grd_gamma0_terrain",
                "observations": sentinel1,
                "interpretation": "Surface backscatter only; it is not direct volumetric or root-zone soil moisture.",
                "root_zone_moisture_inferred": False,
            },
            "wapor_relative_soil_moisture_index": {
                "observations": wapor,
                "descriptive_trends_by_mapset": wapor_rsm_trends,
                "not_volumetric_soil_moisture": True,
                "not_direct_root_zone_measurement": True,
            },
            "open_meteo_forecast": {
                "source_id": "open_meteo_forecast",
                "et0_reference": forecast["et0_reference"],
                "raw_precipitation": forecast["raw_precipitation"],
                "raw_precipitation_is_effective_rainfall": False,
            },
            "open_meteo_era5_reanalysis": {
                "source_id": "open_meteo_era5_seamless_reanalysis",
                "et0_reference": historical["et0_reference"],
                "et0_reference_trend": historical_et0_trend,
                "raw_precipitation": historical["raw_precipitation"],
                "raw_precipitation_observation_count": historical_precipitation_count,
                "evidence_class": "MODEL_ESTIMATE",
                "raw_precipitation_is_effective_rainfall": False,
                "separate_product_from_forecast": True,
                "independent_validation": False,
            },
        },
        "root_zone_context": root_zone,
        "irrigation_event_intelligence": irrigation_event_intelligence,
        "data_quality": {
            "persisted_snapshot_count": len(snapshots),
            "legacy_assessment_evidence_record_count": len(assessment_evidence_records),
            "usable_snapshot_count": len(valid_snapshots),
            "snapshot_assessment_date_min": (
                min(all_snapshot_dates).isoformat() if all_snapshot_dates else None
            ),
            "snapshot_assessment_date_max": (
                max(all_snapshot_dates).isoformat() if all_snapshot_dates else None
            ),
            "latest_remote_observation_date": (
                latest_observation_date.isoformat() if latest_observation_date else None
            ),
            "latest_remote_observation_age_days": age_days,
            "freshness_rule_applied": False,
            "no_data_converted_to_zero": False,
        },
        "policy": {
            "operational_recommendation_allowed": False,
            "irrigation_instruction": None,
            "crop_disease_diagnosis_allowed": False,
            "crop_type_inference_is_validated": False,
            "provider_values_averaged": False,
            "time_series_gaps_filled": False,
            "field_accuracy_validated": False,
            "field_validation_deferred_until_after_phase5": True,
        },
    }
