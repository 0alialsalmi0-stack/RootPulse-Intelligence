"""FAO-56 reference phenology resolver for farms with a recorded planting date.

Stage durations are indicative FAO-56 Table 11 references. The resolver
preserves crop/planting-window scenarios and management-dependent Kc ranges;
it does not claim locally observed phenology or authorize irrigation.
"""
from __future__ import annotations

import itertools
import json
import math
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from crop_reference_catalog import CropReferenceError, load_crop_catalog


PHENOLOGY_CATALOG_PATH = (
    Path(__file__).resolve().parents[2]
    / "android"
    / "rootpulse"
    / "src"
    / "main"
    / "assets"
    / "crop_phenology_reference.json"
)
STAGES = ("INITIAL", "DEVELOPMENT", "MID_SEASON", "LATE_SEASON")
STAGE_KEYS = ("initial", "development", "mid_season", "late_season")


class CropPhenologyError(ValueError):
    """Raised when crop phenology context or reference data is malformed."""


@lru_cache(maxsize=1)
def load_phenology_catalog() -> dict:
    try:
        catalog = json.loads(PHENOLOGY_CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CropPhenologyError(
            "FAO-56 crop phenology reference catalogue is unavailable or invalid."
        ) from exc
    if (
        catalog.get("catalog_id") != "ROOTPULSE_FAO56_TABLE11_PHENOLOGY"
        or catalog.get("operational_use_allowed") is not False
        or not isinstance(catalog.get("scenarios"), list)
    ):
        raise CropPhenologyError("FAO-56 crop phenology catalogue schema is invalid.")
    return catalog


def _numeric_values(parameter: Any, label: str) -> list[float]:
    if parameter is None:
        return []
    if not isinstance(parameter, dict):
        raise CropPhenologyError(f"{label} must be a reference parameter object.")
    raw_values = []
    if parameter.get("value") is not None:
        raw_values = [parameter["value"]]
    elif isinstance(parameter.get("values"), list):
        raw_values = parameter["values"]
    elif isinstance(parameter.get("range"), dict):
        raw_range = parameter["range"]
        raw_values = [raw_range.get("min"), raw_range.get("max")]
    else:
        return []

    values = []
    for raw in raw_values:
        if isinstance(raw, bool):
            raise CropPhenologyError(f"{label} contains a boolean value.")
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise CropPhenologyError(f"{label} contains a non-numeric value.") from exc
        if not math.isfinite(value) or not 0 <= value <= 3:
            raise CropPhenologyError(f"{label} contains an out-of-range Kc value.")
        values.append(value)
    return sorted(set(values))


def _crop_variants(crop: dict) -> list[dict]:
    scenarios = crop.get("management_scenarios") or []
    if not scenarios:
        return [{
            "id": None,
            "kc_ini": crop.get("kc_ini"),
            "kc_mid": crop.get("kc_mid"),
            "kc_end": crop.get("kc_end"),
        }]
    variants = []
    for scenario in scenarios:
        if not isinstance(scenario, dict) or not isinstance(scenario.get("id"), str):
            raise CropPhenologyError("Crop management scenario is malformed.")
        variants.append({
            "id": scenario["id"],
            "kc_ini": scenario.get("kc_ini"),
            "kc_mid": scenario.get("kc_mid"),
            "kc_end": scenario.get("kc_end"),
        })
    return variants


def _all_stage_kc_values(crop: dict) -> list[float]:
    values = []
    for variant in _crop_variants(crop):
        for key in ("kc_ini", "kc_mid", "kc_end"):
            values.extend(_numeric_values(variant.get(key), f"{crop['code']}.{key}"))
    return values


def _duration_options(scenario: dict) -> list[tuple[int, int, int, int]]:
    stage_days = scenario.get("stage_days")
    if not isinstance(stage_days, dict):
        raise CropPhenologyError("Phenology scenario stage_days must be an object.")
    choices = []
    for key in STAGE_KEYS:
        bounds = stage_days.get(key)
        if not isinstance(bounds, dict):
            raise CropPhenologyError(f"Phenology scenario {key} duration is missing.")
        minimum = bounds.get("min")
        maximum = bounds.get("max")
        if (
            isinstance(minimum, bool) or isinstance(maximum, bool)
            or not isinstance(minimum, int) or not isinstance(maximum, int)
            or minimum <= 0 or maximum < minimum or maximum > 365
        ):
            raise CropPhenologyError(f"Phenology scenario {key} duration is invalid.")
        choices.append(sorted(set((minimum, maximum))))

    combinations = sorted(set(itertools.product(*choices)))
    total = scenario.get("total_days")
    if not isinstance(total, dict):
        raise CropPhenologyError("Phenology scenario total_days is missing.")
    total_min = total.get("min")
    total_max = total.get("max")
    if (
        isinstance(total_min, bool) or isinstance(total_max, bool)
        or not isinstance(total_min, int) or not isinstance(total_max, int)
        or total_min <= 0 or total_max < total_min or total_max > 365
    ):
        raise CropPhenologyError("Phenology scenario published total duration is invalid.")
    return combinations


def _stage_for_days_after_planting(
    days_after_planting: int,
    durations: tuple[int, int, int, int],
    published_total: dict,
) -> tuple[str, float | None]:
    initial, development, mid_season, late_season = durations
    stage_duration_total = sum(durations)
    total_min = published_total["min"]
    total_max = published_total["max"]
    # If the publication's total and its individual stage lengths disagree,
    # preserve the discrepancy. Never guess which source value is correct.
    if total_min <= stage_duration_total <= total_max:
        completion_boundary = stage_duration_total
        conflict_boundary = None
    elif total_min == total_max:
        completion_boundary = max(stage_duration_total, total_min)
        conflict_boundary = min(stage_duration_total, total_min)
    else:
        completion_boundary = max(stage_duration_total, total_max)
        conflict_boundary = min(stage_duration_total, total_min)
    if days_after_planting >= completion_boundary:
        return "CYCLE_COMPLETE", None
    if conflict_boundary is not None and days_after_planting >= conflict_boundary:
        return "REFERENCE_DURATION_CONFLICT", None
    if days_after_planting < initial:
        return "INITIAL", None
    if days_after_planting < initial + development:
        return "DEVELOPMENT", (
            days_after_planting - initial
        ) / development
    if days_after_planting < initial + development + mid_season:
        return "MID_SEASON", None
    return "LATE_SEASON", (
        days_after_planting - initial - development - mid_season
    ) / late_season


def _stage_window_for_days_after_planting(
    planting_date: date,
    days_after_planting: int,
    durations: tuple[int, int, int, int],
    published_total: dict,
    scenario_id: str,
) -> dict | None:
    stage, _ = _stage_for_days_after_planting(
        days_after_planting, durations, published_total
    )
    if stage not in STAGES:
        return None
    initial, development, mid_season, late_season = durations
    offsets = {
        "INITIAL": (0, initial - 1),
        "DEVELOPMENT": (initial, initial + development - 1),
        "MID_SEASON": (
            initial + development,
            initial + development + mid_season - 1,
        ),
        "LATE_SEASON": (
            initial + development + mid_season,
            initial + development + mid_season + late_season - 1,
        ),
    }
    start_offset, end_offset = offsets[stage]
    return {
        "scenario_id": scenario_id,
        "stage_code": stage,
        "start_date": (planting_date + timedelta(days=start_offset)).isoformat(),
        "end_date": (planting_date + timedelta(days=end_offset)).isoformat(),
        "duration_days": end_offset - start_offset + 1,
        "duration_scenario_days": list(durations),
        "window_semantics": "FAO56_REFERENCE_DAYS_AFTER_PLANTING_INCLUSIVE",
    }


def _all_stage_windows_for_durations(
    planting_date: date,
    durations: tuple[int, int, int, int],
    scenario_id: str,
) -> list[dict]:
    initial, development, mid_season, late_season = durations
    offsets = {
        "INITIAL": (0, initial - 1),
        "DEVELOPMENT": (initial, initial + development - 1),
        "MID_SEASON": (
            initial + development,
            initial + development + mid_season - 1,
        ),
        "LATE_SEASON": (
            initial + development + mid_season,
            initial + development + mid_season + late_season - 1,
        ),
    }
    windows = []
    for stage_code, (start_offset, end_offset) in offsets.items():
        windows.append({
            "scenario_id": scenario_id,
            "stage_code": stage_code,
            "start_date": (planting_date + timedelta(days=start_offset)).isoformat(),
            "end_date": (planting_date + timedelta(days=end_offset)).isoformat(),
            "duration_days": end_offset - start_offset + 1,
            "duration_scenario_days": list(durations),
            "window_semantics": "FAO56_REFERENCE_DAYS_AFTER_PLANTING_INCLUSIVE",
        })
    return windows


def _summarize_stage_windows(windows: list[dict], resolved_stage: str | None) -> dict:
    if not windows or resolved_stage is None:
        return {
            "status": "UNRESOLVED",
            "resolved_stage_code": None,
            "start_date": None,
            "end_date_range": None,
            "candidate_windows": windows,
        }
    matching = [item for item in windows if item["stage_code"] == resolved_stage]
    if len(matching) != len(windows):
        return {
            "status": "AMBIGUOUS_STAGE",
            "resolved_stage_code": None,
            "start_date": None,
            "end_date_range": None,
            "candidate_windows": windows,
        }
    start_dates = sorted({item["start_date"] for item in matching})
    end_dates = sorted({item["end_date"] for item in matching})
    if len(start_dates) != 1:
        return {
            "status": "AMBIGUOUS_START_DATE",
            "resolved_stage_code": resolved_stage,
            "start_date": None,
            "end_date_range": {
                "minimum": end_dates[0],
                "maximum": end_dates[-1],
            },
            "candidate_windows": windows,
        }
    return {
        "status": "RESOLVED" if len(end_dates) == 1 else "END_DATE_RANGE",
        "resolved_stage_code": resolved_stage,
        "start_date": start_dates[0],
        "end_date_range": {
            "minimum": end_dates[0],
            "maximum": end_dates[-1],
        },
        "candidate_windows": windows,
    }


def _kc_values_for_stage(
    variants: list[dict],
    stage: str,
    development_fraction: float | None,
    late_fraction: float | None,
    crop_code: str,
) -> list[float]:
    values = []
    for variant in variants:
        ini = _numeric_values(variant.get("kc_ini"), f"{crop_code}.{variant['id']}.kc_ini")
        mid = _numeric_values(variant.get("kc_mid"), f"{crop_code}.{variant['id']}.kc_mid")
        end = _numeric_values(variant.get("kc_end"), f"{crop_code}.{variant['id']}.kc_end")
        if stage == "INITIAL":
            values.extend(ini)
        elif stage == "DEVELOPMENT":
            if development_fraction is None:
                raise CropPhenologyError("Development stage requires a progress fraction.")
            values.extend(
                start + development_fraction * (peak - start)
                for start, peak in itertools.product(ini, mid)
            )
        elif stage == "MID_SEASON":
            values.extend(mid)
        elif stage == "LATE_SEASON":
            if late_fraction is None:
                raise CropPhenologyError("Late-season stage requires a progress fraction.")
            values.extend(
                peak + late_fraction * (finish - peak)
                for peak, finish in itertools.product(mid, end)
            )
    return [value for value in values if math.isfinite(value) and 0 <= value <= 3]


def _range(values: list[float]) -> dict | None:
    if not values:
        return None
    return {
        "min": round(min(values), 6),
        "max": round(max(values), 6),
        "units": "dimensionless",
    }


def _find_crop(crop_code: str) -> dict | None:
    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise CropPhenologyError("Crop coefficient reference catalogue is unavailable.") from exc
    if catalog.get("operational_use_allowed") is not False:
        raise CropPhenologyError("Crop coefficient catalogue must remain non-operational.")
    return next(
        (item for item in catalog.get("crops", []) if item.get("code") == crop_code),
        None,
    )


def resolve_crop_phenology(
    crop_code: str,
    planting_date_iso: str | None,
    assessment_date: date,
) -> dict:
    """Resolve a reference growth-stage scenario from existing planting date."""
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropPhenologyError("crop_code is required.")
    code = crop_code.strip().upper()
    if not isinstance(assessment_date, date):
        raise CropPhenologyError("assessment_date must be a date.")
    crop = _find_crop(code)
    if crop is None:
        return {
            "status": "UNSUPPORTED_CROP",
            "crop_code": code,
            "reason": "CROP_NOT_IN_VERSIONED_CROP_REFERENCE_CATALOGUE",
            "operational_use_allowed": False,
        }

    variants = _crop_variants(crop)
    all_kc_values = _all_stage_kc_values(crop)
    base = {
        "crop_code": code,
        "crop_name_ar": crop.get("name_ar"),
        "crop_name_en": crop.get("name_en"),
        "assessment_date": assessment_date.isoformat(),
        "crop_reference_sources": crop.get("sources", []),
        "phenology_source_id": "FAO56_TABLE11",
        "phenology_catalog_id": "ROOTPULSE_FAO56_TABLE11_PHENOLOGY",
        "root_depth_reference_m": crop.get("root_depth_m"),
        "reference_only": True,
        "locally_calibrated": False,
        "operational_use_allowed": False,
        "climate_adjustment_pending": True,
        "initial_wetting_frequency_adjustment_pending": True,
        "current_effective_root_depth_inferred": False,
        "current_root_zone_depletion_calculated": False,
        "kc_semantics": "UNADJUSTED_FAO56_SINGLE_CROP_COEFFICIENT_REFERENCE",
        "stage_window": {
            "status": "UNRESOLVED",
            "resolved_stage_code": None,
            "start_date": None,
            "end_date_range": None,
            "candidate_windows": [],
        },
        "stage_windows_by_code": {
            stage_code: {
                "status": "UNRESOLVED",
                "resolved_stage_code": stage_code,
                "start_date": None,
                "end_date_range": None,
                "candidate_windows": [],
            }
            for stage_code in STAGES
        },
    }

    if planting_date_iso is None or (
        isinstance(planting_date_iso, str) and not planting_date_iso.strip()
    ):
        return {
            **base,
            "status": "PLANTING_DATE_MISSING",
            "planting_date_iso": None,
            "days_after_planting": None,
            "possible_stages": list(STAGES),
            "resolved_stage_code": None,
            "kc_reference_range": _range(all_kc_values),
            "reason": "EXISTING_FARM_RECORD_HAS_NO_PLANTING_DATE",
        }
    if not isinstance(planting_date_iso, str):
        raise CropPhenologyError("planting_date_iso must be an ISO date string.")
    try:
        planting_date = date.fromisoformat(planting_date_iso)
    except ValueError as exc:
        raise CropPhenologyError("planting_date_iso must use YYYY-MM-DD.") from exc

    days_after_planting = (assessment_date - planting_date).days
    if days_after_planting < 0:
        return {
            **base,
            "status": "NOT_PLANTED",
            "planting_date_iso": planting_date.isoformat(),
            "days_after_planting": days_after_planting,
            "possible_stages": [],
            "resolved_stage_code": None,
            "kc_reference_range": None,
            "reason": "PLANTING_DATE_IS_AFTER_ASSESSMENT_DATE",
        }

    try:
        phenology_catalog = load_phenology_catalog()
    except CropPhenologyError:
        raise
    scenarios = [
        item for item in phenology_catalog["scenarios"]
        if item.get("crop_code") == code
        and planting_date.month in item.get("planting_months", [])
    ]
    if not scenarios:
        available = [
            {
                "scenario_id": item.get("scenario_id"),
                "planting_months": item.get("planting_months", []),
                "climate_region": item.get("climate_region"),
            }
            for item in phenology_catalog["scenarios"]
            if item.get("crop_code") == code
        ]
        status = "NO_APPLICABLE_PLANTING_WINDOW" if available else "STAGE_DURATION_REFERENCE_UNAVAILABLE"
        return {
            **base,
            "status": status,
            "planting_date_iso": planting_date.isoformat(),
            "days_after_planting": days_after_planting,
            "possible_stages": list(STAGES) if available else [],
            "resolved_stage_code": None,
            "kc_reference_range": _range(all_kc_values),
            "available_reference_scenarios": available,
            "reason": (
                "PLANTING_MONTH_DOES_NOT_MATCH_ANY_SUPPORTED_FAO56_SCENARIO"
                if available else "NO_FAO56_TABLE11_STAGE_DURATION_SCENARIO_FOR_CROP"
            ),
        }

    stage_options = []
    kc_values = []
    stage_progress_values: dict[str, list[float]] = {}
    scenario_summaries = []
    all_stage_windows = []
    all_reference_stage_windows = []
    for scenario in scenarios:
        durations_list = _duration_options(scenario)
        scenario_stage_values = []
        scenario_kc_values = []
        scenario_stage_windows = []
        for durations in durations_list:
            stage, progress = _stage_for_days_after_planting(
                days_after_planting, durations, scenario["total_days"]
            )
            scenario_stage_values.append(stage)
            if progress is not None:
                stage_progress_values.setdefault(stage, []).append(progress)
            stage_window = _stage_window_for_days_after_planting(
                planting_date,
                days_after_planting,
                durations,
                scenario["total_days"],
                scenario["scenario_id"],
            )
            if stage_window is not None:
                scenario_stage_windows.append(stage_window)
                all_stage_windows.append(stage_window)
            all_reference_stage_windows.extend(
                _all_stage_windows_for_durations(
                    planting_date, durations, scenario["scenario_id"]
                )
            )
            if stage == "DEVELOPMENT":
                scenario_kc_values.extend(
                    _kc_values_for_stage(
                        variants, stage, progress, None, code
                    )
                )
            elif stage == "LATE_SEASON":
                scenario_kc_values.extend(
                    _kc_values_for_stage(
                        variants, stage, None, progress, code
                    )
                )
            elif stage in {"INITIAL", "MID_SEASON"}:
                scenario_kc_values.extend(
                    _kc_values_for_stage(variants, stage, None, None, code)
                )
        stage_options.extend(scenario_stage_values)
        kc_values.extend(scenario_kc_values)
        scenario_summaries.append({
            "scenario_id": scenario["scenario_id"],
            "planting_months": scenario["planting_months"],
            "climate_region": scenario["climate_region"],
            "regional_applicability": scenario["regional_applicability"],
            "stage_days": scenario["stage_days"],
            "total_days": scenario["total_days"],
            "stage_duration_sum_days": sorted({sum(item) for item in durations_list}),
            "published_total_matches_stage_duration_sum": all(
                scenario["total_days"]["min"] <= sum(item) <= scenario["total_days"]["max"]
                for item in durations_list
            ),
            "possible_stages": sorted(set(scenario_stage_values)),
            "candidate_stage_windows": scenario_stage_windows,
            "source_page": scenario.get("source_page"),
        })

    possible_stages = [
        stage for stage in (*STAGES, "REFERENCE_DURATION_CONFLICT", "CYCLE_COMPLETE")
        if stage in set(stage_options)
    ]
    if possible_stages == ["CYCLE_COMPLETE"]:
        status = "REFERENCE_CYCLE_COMPLETE"
        resolved_stage = None
        kc_range = None
    elif possible_stages == ["REFERENCE_DURATION_CONFLICT"]:
        status = "REFERENCE_DURATION_CONFLICT"
        resolved_stage = None
        kc_range = None
    elif len(possible_stages) == 1:
        status = "STAGE_RESOLVED"
        resolved_stage = possible_stages[0]
        kc_range = _range(kc_values)
    else:
        status = "STAGE_AMBIGUOUS"
        resolved_stage = None
        kc_range = _range(kc_values)

    stage_window_summary = _summarize_stage_windows(all_stage_windows, resolved_stage)
    stage_progress_fraction_range = _range(
        stage_progress_values.get(resolved_stage, [])
        if resolved_stage is not None else []
    )
    stage_windows_by_code = {
        stage_code: _summarize_stage_windows(
            [
                item for item in all_reference_stage_windows
                if item["stage_code"] == stage_code
            ],
            stage_code,
        )
        for stage_code in STAGES
    }
    return {
        **base,
        "status": status,
        "planting_date_iso": planting_date.isoformat(),
        "days_after_planting": days_after_planting,
        "possible_stages": possible_stages,
        "resolved_stage_code": resolved_stage,
        "stage_progress_fraction_range": stage_progress_fraction_range,
        "stage_window": stage_window_summary,
        "stage_windows_by_code": stage_windows_by_code,
        "kc_reference_range": kc_range,
        "management_scenarios_aggregated": bool(crop.get("management_scenarios")),
        "management_scenario_count": len(variants),
        "reference_scenarios": scenario_summaries,
        "reason": (
            None if status == "STAGE_RESOLVED"
            else "FAO56_PUBLISHED_TOTAL_DOES_NOT_MATCH_STAGE_DURATION_SUM"
            if status == "REFERENCE_DURATION_CONFLICT"
            else "MULTIPLE_REFERENCE_DURATION_SCENARIOS_GIVE_DIFFERENT_STAGES"
            if status == "STAGE_AMBIGUOUS"
            else "FAO56_REFERENCE_GROWING_CYCLE_COMPLETE"
        ),
    }
