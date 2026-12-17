"""Multi-day, non-operational root-zone water-balance sensitivity envelope.

The model propagates endpoint scenarios from reference Kc, SoilGrids-derived
potential TAW, a current depletion interval, forecast ET0 and raw precipitation.
Raw precipitation is bounded as 0..P for effective rainfall; it is never treated
as an effective-rainfall estimate. Results are not probabilities or irrigation
instructions.
"""
from __future__ import annotations

import itertools
import math
from datetime import date, datetime, timedelta
from typing import Any

from crop_phenology import CropPhenologyError, resolve_crop_phenology
from crop_reference_catalog import CropReferenceError, load_crop_catalog


MODEL_VERSION = "ROOTPULSE_MULTI_DAY_ROOT_ZONE_ENVELOPE_1.1"
MAX_FORECAST_DAYS = 7
MAX_SCENARIOS = 262144


class ForecastWaterBalanceError(ValueError):
    """Invalid or insufficiently traceable forecast water-balance input."""


def _finite(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise ForecastWaterBalanceError(f"{label} must be numeric, not boolean.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ForecastWaterBalanceError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise ForecastWaterBalanceError(
            f"{label} must be finite and within [{minimum}, {maximum}]."
        )
    return number


def _source_ids(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not value or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise ForecastWaterBalanceError(
            f"{label} must contain at least one non-empty provenance ID."
        )
    return [item.strip() for item in value]


def _endpoints(minimum: float, maximum: float) -> tuple[float, ...]:
    return (minimum,) if minimum == maximum else (minimum, maximum)


def _load_crop_reference(crop_code: str) -> dict:
    try:
        catalog = load_crop_catalog()
    except CropReferenceError as exc:
        raise ForecastWaterBalanceError(
            "Versioned crop reference catalogue is unavailable."
        ) from exc
    if catalog.get("operational_use_allowed") is not False:
        raise ForecastWaterBalanceError(
            "Crop reference catalogue must remain non-operational."
        )
    crop = next(
        (
            item for item in catalog.get("crops", [])
            if item.get("code") == crop_code.strip().upper()
        ),
        None,
    )
    if crop is None:
        raise ForecastWaterBalanceError("Crop is not present in the reference catalogue.")
    p_value = _finite(crop.get("p_at_etc_5"), "crop.p_at_etc_5", 0.1, 0.8)
    return {**crop, "p_at_etc_5": p_value}


def _read_taw_range(taw_range: dict) -> tuple[float, float, list[str]]:
    if not isinstance(taw_range, dict):
        raise ForecastWaterBalanceError("taw_range_mm is required.")
    minimum = _finite(taw_range.get("min"), "taw_range_mm.min", 0.000001, 2000.0)
    maximum = _finite(taw_range.get("max"), "taw_range_mm.max", 0.000001, 2000.0)
    if minimum > maximum:
        raise ForecastWaterBalanceError("TAW range is reversed.")
    sources = _source_ids(taw_range.get("source_ids"), "taw_range_mm.source_ids")
    return minimum, maximum, sources


def _read_initial_depletion(
    initial_range: dict | None,
    taw_max: float,
    assessment_date: date,
) -> tuple[float, float, list[str], bool]:
    if initial_range is None:
        return (
            0.0,
            taw_max,
            ["UNINITIALIZED_STATE_FULL_TAW_BOUND"],
            False,
        )
    if not isinstance(initial_range, dict):
        raise ForecastWaterBalanceError("initial_depletion_range_mm must be an object.")
    state_date = initial_range.get("state_date")
    try:
        parsed_state_date = date.fromisoformat(state_date)
    except (TypeError, ValueError) as exc:
        raise ForecastWaterBalanceError(
            "initial_depletion_range_mm.state_date must use YYYY-MM-DD."
        ) from exc
    if parsed_state_date.isoformat() != state_date or parsed_state_date != assessment_date:
        raise ForecastWaterBalanceError(
            "Initial depletion state must be current for assessment_date; replay is required."
        )
    minimum = _finite(
        initial_range.get("min"), "initial_depletion_range_mm.min", 0.0, 2000.0
    )
    maximum = _finite(
        initial_range.get("max"), "initial_depletion_range_mm.max", 0.0, 2000.0
    )
    if minimum > maximum or maximum > taw_max:
        raise ForecastWaterBalanceError(
            "Initial depletion range must be ordered and not exceed the maximum TAW."
        )
    sources = _source_ids(
        initial_range.get("source_ids"), "initial_depletion_range_mm.source_ids"
    )
    return minimum, maximum, sources, True


def _forecast_inputs(
    forecast_records: list[dict],
    assessment_date: date,
) -> list[dict]:
    if not isinstance(forecast_records, list) or not 1 <= len(forecast_records) <= MAX_FORECAST_DAYS:
        raise ForecastWaterBalanceError(
            f"forecast_records must contain 1 to {MAX_FORECAST_DAYS} future daily records."
        )
    normalized = []
    expected_date = assessment_date + timedelta(days=1)
    for index, record in enumerate(forecast_records):
        if not isinstance(record, dict):
            raise ForecastWaterBalanceError(f"forecast_records[{index}] must be an object.")
        raw_date = record.get("date")
        try:
            record_date = date.fromisoformat(raw_date)
        except (TypeError, ValueError) as exc:
            raise ForecastWaterBalanceError(
                f"forecast_records[{index}].date must use YYYY-MM-DD."
            ) from exc
        if record_date.isoformat() != raw_date or record_date != expected_date:
            raise ForecastWaterBalanceError(
                "Forecast records must be consecutive and start the day after assessment_date."
            )
        et0 = _finite(
            record.get("et0_fao_evapotranspiration"),
            f"forecast_records[{index}].et0_fao_evapotranspiration",
            0.0,
            25.0,
        )
        raw_rain_value = record.get("precipitation_sum")
        rainfall_bound = record.get("effective_rainfall_bound_mm")
        if rainfall_bound is None:
            raw_rain = _finite(
                raw_rain_value,
                f"forecast_records[{index}].precipitation_sum",
                0.0,
                1000.0,
            )
            effective_rain_min = 0.0
            effective_rain_max = raw_rain
            effective_rain_sources = [
                "OPEN_METEO_RAW_PRECIPITATION_ZERO_TO_RAW_BOUND"
            ]
            effective_rain_quantity_bases = ["MODEL_ESTIMATE_BOUND"]
        else:
            if not isinstance(rainfall_bound, dict):
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}].effective_rainfall_bound_mm must be an object."
                )
            effective_rain_min = _finite(
                rainfall_bound.get("min"),
                f"forecast_records[{index}].effective_rainfall_bound_mm.min",
                0.0,
                1000.0,
            )
            effective_rain_max = _finite(
                rainfall_bound.get("max"),
                f"forecast_records[{index}].effective_rainfall_bound_mm.max",
                0.0,
                1000.0,
            )
            if effective_rain_min > effective_rain_max:
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}] effective rainfall bound is reversed."
                )
            raw_rain = (
                None if raw_rain_value is None
                else _finite(
                    raw_rain_value,
                    f"forecast_records[{index}].precipitation_sum",
                    0.0,
                    1000.0,
                )
            )
            if raw_rain is not None and effective_rain_max > raw_rain + 1e-9:
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}] effective rainfall bound cannot exceed raw precipitation."
                )
            effective_rain_sources = _source_ids(
                rainfall_bound.get("source_ids"),
                f"forecast_records[{index}].effective_rainfall_bound_mm.source_ids",
            )
            effective_rain_quantity_bases = rainfall_bound.get(
                "quantity_bases", ["SEPARATELY_SOURCED_BOUND"]
            )
            if not isinstance(effective_rain_quantity_bases, list) or any(
                not isinstance(item, str) or not item.strip()
                for item in effective_rain_quantity_bases
            ):
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}] rainfall quantity bases are invalid."
                )

        estimated_rainfall_ids = record.get(
            "estimated_rainfall_operation_source_ids_not_used", []
        )
        if not isinstance(estimated_rainfall_ids, list) or any(
            not isinstance(item, str) or not item.strip()
            for item in estimated_rainfall_ids
        ):
            raise ForecastWaterBalanceError(
                f"forecast_records[{index}] estimated rainfall operation IDs are invalid."
            )

        irrigation_bound = record.get("net_irrigation_bound_mm")
        if irrigation_bound is None:
            net_irrigation_min = 0.0
            net_irrigation_max = 0.0
            net_irrigation_sources = ["NO_IRRIGATION_OPERATION_LOGGED"]
            net_irrigation_quantity_bases = ["NO_RECORDED_OPERATION"]
        else:
            if not isinstance(irrigation_bound, dict):
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}].net_irrigation_bound_mm must be an object."
                )
            net_irrigation_min = _finite(
                irrigation_bound.get("min"),
                f"forecast_records[{index}].net_irrigation_bound_mm.min",
                0.0,
                2000.0,
            )
            net_irrigation_max = _finite(
                irrigation_bound.get("max"),
                f"forecast_records[{index}].net_irrigation_bound_mm.max",
                0.0,
                2000.0,
            )
            if net_irrigation_min > net_irrigation_max:
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}] net irrigation bound is reversed."
                )
            net_irrigation_sources = _source_ids(
                irrigation_bound.get("source_ids"),
                f"forecast_records[{index}].net_irrigation_bound_mm.source_ids",
            )
            net_irrigation_quantity_bases = irrigation_bound.get(
                "quantity_bases", ["SEPARATELY_SOURCED_BOUND"]
            )
            if not isinstance(net_irrigation_quantity_bases, list) or any(
                not isinstance(item, str) or not item.strip()
                for item in net_irrigation_quantity_bases
            ):
                raise ForecastWaterBalanceError(
                    f"forecast_records[{index}] irrigation quantity bases are invalid."
                )

        normalized.append({
            "date": record_date.isoformat(),
            "et0_mm_day": et0,
            "raw_precipitation_mm": raw_rain,
            "effective_rainfall_min_mm": effective_rain_min,
            "effective_rainfall_max_mm": effective_rain_max,
            "effective_rainfall_source_ids": effective_rain_sources,
            "effective_rainfall_quantity_bases": effective_rain_quantity_bases,
            "estimated_rainfall_operation_source_ids_not_used": estimated_rainfall_ids,
            "net_irrigation_min_mm": net_irrigation_min,
            "net_irrigation_max_mm": net_irrigation_max,
            "net_irrigation_source_ids": net_irrigation_sources,
            "net_irrigation_quantity_bases": net_irrigation_quantity_bases,
        })
        expected_date += timedelta(days=1)
    return normalized


def _validate_climate_adjusted_kc_context(
    crop_code: str,
    context: dict | None,
) -> dict | None:
    """Validate a farm-assessment Kc result before stage-specific forecast use."""
    if context is None:
        return None
    if not isinstance(context, dict):
        raise ForecastWaterBalanceError(
            "climate_adjusted_crop_coefficients must be an object."
        )
    if context.get("status") not in {"FULLY_ADJUSTED", "PARTIALLY_ADJUSTED"}:
        return None
    if (
        context.get("crop_code") != crop_code.strip().upper()
        or context.get("catalog_id") != "ROOTPULSE_FAO56_REV1_2025_REFERENCE"
        or context.get("reference_only") is not True
        or context.get("operational_use_allowed") is not False
    ):
        raise ForecastWaterBalanceError(
            "Climate-adjusted Kc context does not match this crop or the non-operational FAO reference contract."
        )
    adjustment = context.get("adjustment")
    if (
        not isinstance(adjustment, dict)
        or adjustment.get("reference_edition") != "FAO56_REVISED_2025"
        or adjustment.get("equation_kc_mid") != "FAO56_REV1_2025_EQ_6_16"
        or adjustment.get("equation_kc_end") != "FAO56_REV1_2025_EQ_6_19"
        or adjustment.get("wind_conversion") != "FAO56_REV1_2025_EQ_3_50_LOG_PROFILE_10M_TO_2M"
        or adjustment.get("operational_use_allowed") is not False
    ):
        raise ForecastWaterBalanceError(
            "Climate-adjusted Kc result is missing the supported FAO-56 Revised 2025 adjustment contract."
        )

    def validate_stage_evidence(stage_name: str, expected_code: str) -> None:
        evidence = context.get(f"{stage_name}_climate_evidence")
        if (
            not isinstance(evidence, dict)
            or evidence.get("stage_code") != expected_code
            or evidence.get("source_id") != "open_meteo_era5_seamless_reanalysis"
            or evidence.get("evidence_class") != "MODEL_ESTIMATE"
        ):
            raise ForecastWaterBalanceError(
                f"{stage_name} Kc adjustment lacks validated ERA5 stage provenance."
            )
        period = evidence.get("stage_period")
        if not isinstance(period, dict):
            raise ForecastWaterBalanceError(
                f"{stage_name} Kc adjustment has no stage coverage metadata."
            )
        valid_days = period.get("valid_day_count")
        expected_days = period.get("expected_observed_day_count")
        coverage = period.get("coverage_fraction")
        if (
            isinstance(valid_days, bool) or not isinstance(valid_days, int)
            or valid_days <= 0 or isinstance(expected_days, bool)
            or not isinstance(expected_days, int) or expected_days != valid_days
            or isinstance(coverage, bool) or not isinstance(coverage, (int, float))
            or not math.isfinite(float(coverage))
            or abs(float(coverage) - 1.0) > 1e-9
        ):
            raise ForecastWaterBalanceError(
                f"{stage_name} Kc adjustment stage climate coverage is incomplete."
            )

    mid_status = context.get("mid_season_status")
    if mid_status != "ADJUSTED":
        raise ForecastWaterBalanceError(
            "A climate-adjusted Kc context must include an adjusted mid-season coefficient."
        )
    validate_stage_evidence("mid_season", "MID_SEASON")
    mid_range = adjustment.get("kc_mid_adjusted_range")
    if not isinstance(mid_range, dict):
        raise ForecastWaterBalanceError("Adjusted Kc_mid range is missing.")
    mid_min = _finite(mid_range.get("min"), "adjusted_kc_mid.min", 0.0, 2.5)
    mid_max = _finite(mid_range.get("max"), "adjusted_kc_mid.max", 0.0, 2.5)
    if mid_min > mid_max:
        raise ForecastWaterBalanceError("Adjusted Kc_mid range is reversed.")

    late_status = context.get("late_season_status")
    late_range = None
    if late_status == "ADJUSTED":
        validate_stage_evidence("late_season", "LATE_SEASON")
        raw_late_range = adjustment.get("kc_end_adjusted_range")
        if not isinstance(raw_late_range, dict):
            raise ForecastWaterBalanceError("Adjusted Kc_end range is missing.")
        late_min = _finite(raw_late_range.get("min"), "adjusted_kc_end.min", 0.0, 2.5)
        late_max = _finite(raw_late_range.get("max"), "adjusted_kc_end.max", 0.0, 2.5)
        if late_min > late_max:
            raise ForecastWaterBalanceError("Adjusted Kc_end range is reversed.")
        late_range = {"min": late_min, "max": late_max}
    elif late_status == "NOT_REQUIRED_KC_END_AT_OR_BELOW_0_45":
        raw_late_range = adjustment.get("kc_end_adjusted_range")
        if not isinstance(raw_late_range, dict):
            raise ForecastWaterBalanceError("Unadjusted Kc_end reference range is missing.")
        late_min = _finite(raw_late_range.get("min"), "kc_end_reference.min", 0.0, 2.5)
        late_max = _finite(raw_late_range.get("max"), "kc_end_reference.max", 0.0, 2.5)
        if late_min > late_max:
            raise ForecastWaterBalanceError("Kc_end reference range is reversed.")
        late_range = {"min": late_min, "max": late_max}
    elif late_status != "LATE_SEASON_CLIMATE_OR_HEIGHT_NOT_READY":
        raise ForecastWaterBalanceError(
            "Climate-adjusted Kc context has an unsupported late-season status."
        )

    return {
        "mid_season": {"min": mid_min, "max": mid_max},
        "late_season": late_range,
        "late_season_status": late_status,
        "reference_edition": "FAO56_REVISED_2025",
    }


def _daily_kc_ranges(
    crop_code: str,
    planting_date_iso: str | None,
    forecast_records: list[dict],
    climate_adjusted_kc_context: dict | None = None,
) -> tuple[list[dict], list[str]]:
    resolved = []
    crop_sources = []
    adjusted_context = _validate_climate_adjusted_kc_context(
        crop_code, climate_adjusted_kc_context
    )
    for record in forecast_records:
        try:
            phenology = resolve_crop_phenology(
                crop_code,
                planting_date_iso,
                date.fromisoformat(record["date"]),
            )
        except CropPhenologyError as exc:
            raise ForecastWaterBalanceError(
                f"Unable to resolve reference Kc for {record['date']}: {exc}"
            ) from exc
        kc = phenology.get("kc_reference_range")
        if not isinstance(kc, dict):
            raise ForecastWaterBalanceError(
                f"No reference Kc range is available for {crop_code} on {record['date']}."
            )
        minimum = _finite(kc.get("min"), f"kc[{record['date']}].min", 0.0, 2.5)
        maximum = _finite(kc.get("max"), f"kc[{record['date']}].max", 0.0, 2.5)
        if minimum > maximum:
            raise ForecastWaterBalanceError(
                f"Reference Kc range is reversed for {record['date']}."
            )
        sources = phenology.get("crop_reference_sources")
        if not isinstance(sources, list) or not sources:
            raise ForecastWaterBalanceError(
                "Crop coefficient reference source provenance is missing."
            )
        crop_sources.extend(
            item for item in sources
            if isinstance(item, str) and item.strip()
        )
        resolved_stage = phenology.get("resolved_stage_code")
        applied_minimum = minimum
        applied_maximum = maximum
        kc_source_id = "ROOTPULSE_FAO56_CROP_REFERENCE_CATALOG"
        kc_adjustment_status = "REFERENCE_ONLY_NOT_CLIMATE_ADJUSTED"
        if adjusted_context is not None and resolved_stage == "MID_SEASON":
            applied_minimum = adjusted_context["mid_season"]["min"]
            applied_maximum = adjusted_context["mid_season"]["max"]
            kc_source_id = "FAO56_REV1_2025_STAGE_CLIMATE_ADJUSTED_REFERENCE"
            kc_adjustment_status = "MID_SEASON_KCMID_CLIMATE_ADJUSTED"
        elif (
            adjusted_context is not None
            and resolved_stage == "LATE_SEASON"
            and adjusted_context["late_season"] is not None
        ):
            progress_range = phenology.get("stage_progress_fraction_range")
            if not isinstance(progress_range, dict):
                raise ForecastWaterBalanceError(
                    "Resolved late-season crop stage is missing its progress fraction."
                )
            progress_min = _finite(
                progress_range.get("min"),
                f"late_season_progress[{record['date']}].min",
                0.0,
                1.0,
            )
            progress_max = _finite(
                progress_range.get("max"),
                f"late_season_progress[{record['date']}].max",
                0.0,
                1.0,
            )
            if progress_min > progress_max:
                raise ForecastWaterBalanceError(
                    "Late-season progress fraction range is reversed."
                )
            trajectory_values = [
                mid_kc + fraction * (end_kc - mid_kc)
                for mid_kc, end_kc, fraction in itertools.product(
                    (
                        adjusted_context["mid_season"]["min"],
                        adjusted_context["mid_season"]["max"],
                    ),
                    (
                        adjusted_context["late_season"]["min"],
                        adjusted_context["late_season"]["max"],
                    ),
                    (progress_min, progress_max),
                )
            ]
            applied_minimum = min(trajectory_values)
            applied_maximum = max(trajectory_values)
            kc_source_id = "FAO56_REV1_2025_STAGE_CLIMATE_ADJUSTED_REFERENCE"
            kc_adjustment_status = (
                "LATE_SEASON_KC_TRAJECTORY_CLIMATE_ADJUSTED"
                if adjusted_context["late_season_status"] == "ADJUSTED"
                else "LATE_SEASON_KCMID_ADJUSTED_KCEND_UNCHANGED_NO_ADJUSTMENT_REQUIRED"
            )
        resolved.append({
            "date": record["date"],
            "kc_min": applied_minimum,
            "kc_max": applied_maximum,
            "kc_reference_min": minimum,
            "kc_reference_max": maximum,
            "resolved_stage_code": resolved_stage,
            "stage_progress_fraction_range": phenology.get(
                "stage_progress_fraction_range"
            ),
            "phenology_status": phenology.get("status"),
            "possible_stages": phenology.get("possible_stages", []),
            "management_scenarios_aggregated": phenology.get(
                "management_scenarios_aggregated", False
            ),
            "management_scenario_count": phenology.get("management_scenario_count", 0),
            "kc_source_id": kc_source_id,
            "kc_adjustment_status": kc_adjustment_status,
            "phenology_source_id": "FAO56_TABLE11",
        })
    return resolved, sorted(set(crop_sources))


def simulate_forecast_root_zone_sensitivity(
    *,
    crop_code: str,
    planting_date_iso: str | None,
    assessment_date: date,
    forecast_records: list[dict],
    taw_range_mm: dict,
    initial_depletion_range_mm: dict | None = None,
    forecast_source_id: str = "open_meteo_forecast",
    max_scenarios: int = MAX_SCENARIOS,
    climate_adjusted_crop_coefficients: dict | None = None,
) -> dict:
    """Propagate low/high parameter endpoints through up to seven forecast days."""
    if not isinstance(assessment_date, date) or isinstance(assessment_date, datetime):
        raise ForecastWaterBalanceError("assessment_date must be a calendar date.")
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise ForecastWaterBalanceError("crop_code is required.")
    if forecast_source_id != "open_meteo_forecast":
        raise ForecastWaterBalanceError("Only the validated Open-Meteo forecast source is currently supported.")
    if (
        isinstance(max_scenarios, bool)
        or not isinstance(max_scenarios, int)
        or not 1 <= max_scenarios <= MAX_SCENARIOS
    ):
        raise ForecastWaterBalanceError(
            f"max_scenarios must be from 1 to {MAX_SCENARIOS}."
        )

    crop = _load_crop_reference(crop_code)
    taw_min, taw_max, taw_sources = _read_taw_range(taw_range_mm)
    initial_min, initial_max, initial_sources, initial_known = _read_initial_depletion(
        initial_depletion_range_mm, taw_max, assessment_date
    )
    records = _forecast_inputs(forecast_records, assessment_date)
    kc_ranges, crop_sources = _daily_kc_ranges(
        crop_code,
        planting_date_iso,
        records,
        climate_adjusted_kc_context=climate_adjusted_crop_coefficients,
    )

    taw_values = _endpoints(taw_min, taw_max)
    initial_values = _endpoints(initial_min, initial_max)
    per_day_options = []
    for record, kc in zip(records, kc_ranges):
        kc_values = _endpoints(kc["kc_min"], kc["kc_max"])
        effective_rain_values = _endpoints(
            record["effective_rainfall_min_mm"],
            record["effective_rainfall_max_mm"],
        )
        net_irrigation_values = _endpoints(
            record["net_irrigation_min_mm"],
            record["net_irrigation_max_mm"],
        )
        per_day_options.append(list(itertools.product(
            kc_values, effective_rain_values, net_irrigation_values
        )))

    scenario_count = (
        len(taw_values)
        * len(initial_values)
        * math.prod(len(options) for options in per_day_options)
    )
    if scenario_count > max_scenarios:
        raise ForecastWaterBalanceError(
            f"Forecast sensitivity grid has {scenario_count} scenarios; limit is {max_scenarios}."
        )

    daily_rows = [
        {
            "date": record["date"],
            "depletion_mm": [],
            "raw_mm": [],
            "etc_potential_mm": [],
            "effective_rainfall_mm": [],
            "net_irrigation_mm": [],
            "triggered": [],
        }
        for record in records
    ]
    valid_scenario_count = 0
    excluded_scenario_count = 0

    for combination in itertools.product(
        taw_values,
        initial_values,
        *per_day_options,
    ):
        taw = combination[0]
        depletion = combination[1]
        if depletion > taw:
            excluded_scenario_count += 1
            continue
        valid_scenario_count += 1

        for index, record in enumerate(records):
            kc_value, effective_rain, net_irrigation = combination[index + 2]
            etc_potential = record["et0_mm_day"] * kc_value
            p_adjusted = min(
                0.8,
                max(0.1, crop["p_at_etc_5"] + 0.04 * (5.0 - etc_potential)),
            )
            raw = p_adjusted * taw
            if depletion <= raw:
                ks = 1.0
            else:
                denominator = (1.0 - p_adjusted) * taw
                ks = 0.0 if denominator <= 0 else min(
                    1.0,
                    max(0.0, (taw - depletion) / denominator),
                )
            available_for_et = max(0.0, taw - depletion + effective_rain + net_irrigation)
            etc_actual = min(ks * etc_potential, available_for_et)
            depletion = min(
                taw,
                max(0.0, depletion + etc_actual - effective_rain - net_irrigation),
            )
            daily_rows[index]["depletion_mm"].append(depletion)
            daily_rows[index]["raw_mm"].append(raw)
            daily_rows[index]["etc_potential_mm"].append(etc_potential)
            daily_rows[index]["effective_rainfall_mm"].append(effective_rain)
            daily_rows[index]["net_irrigation_mm"].append(net_irrigation)
            daily_rows[index]["triggered"].append(depletion >= raw)

    if valid_scenario_count == 0:
        raise ForecastWaterBalanceError(
            "No physically valid forecast scenarios remain."
        )

    daily_results = []
    for row in daily_rows:
        triggered_count = sum(1 for item in row["triggered"] if item)
        if excluded_scenario_count > 0:
            status = "UNCERTAIN_OR_INCOMPLETE_RANGE"
        elif triggered_count == valid_scenario_count:
            status = "RAW_DEPLETION_THRESHOLD_CROSSED_ACROSS_GRID"
        elif triggered_count == 0:
            status = "RAW_DEPLETION_THRESHOLD_NOT_CROSSED_ACROSS_GRID"
        else:
            status = "UNCERTAIN_OR_INCOMPLETE_RANGE"

        def span(key: str) -> dict:
            values = row[key]
            return {
                "minimum": round(min(values), 4),
                "maximum": round(max(values), 4),
            }

        daily_index = len(daily_results)
        daily_results.append({
            "date": row["date"],
            "status": status,
            "phenology_status": kc_ranges[daily_index]["phenology_status"],
            "possible_stages": kc_ranges[daily_index]["possible_stages"],
            "resolved_stage_code": kc_ranges[daily_index]["resolved_stage_code"],
            "stage_progress_fraction_range": kc_ranges[daily_index][
                "stage_progress_fraction_range"
            ],
            "management_scenarios_aggregated": kc_ranges[daily_index][
                "management_scenarios_aggregated"
            ],
            "management_scenario_count": kc_ranges[daily_index][
                "management_scenario_count"
            ],
            "kc_reference_range": {
                "min": kc_ranges[daily_index]["kc_reference_min"],
                "max": kc_ranges[daily_index]["kc_reference_max"],
            },
            "kc_applied_range": {
                "min": kc_ranges[daily_index]["kc_min"],
                "max": kc_ranges[daily_index]["kc_max"],
            },
            "kc_source_id": kc_ranges[daily_index]["kc_source_id"],
            "kc_adjustment_status": kc_ranges[daily_index]["kc_adjustment_status"],
            "depletion_range_mm": span("depletion_mm"),
            "readily_available_water_range_mm": span("raw_mm"),
            "potential_crop_et_range_mm": span("etc_potential_mm"),
            "effective_rainfall_bound_mm": span("effective_rainfall_mm"),
            "net_irrigation_bound_mm": span("net_irrigation_mm"),
            "effective_rainfall_source_ids": records[daily_index][
                "effective_rainfall_source_ids"
            ],
            "net_irrigation_source_ids": records[daily_index][
                "net_irrigation_source_ids"
            ],
            "effective_rainfall_quantity_bases": records[daily_index][
                "effective_rainfall_quantity_bases"
            ],
            "net_irrigation_quantity_bases": records[daily_index][
                "net_irrigation_quantity_bases"
            ],
            "estimated_rainfall_operation_source_ids_not_used": records[daily_index][
                "estimated_rainfall_operation_source_ids_not_used"
            ],
            "triggered_scenario_count": triggered_count,
            "not_triggered_scenario_count": valid_scenario_count - triggered_count,
            "scenario_count": valid_scenario_count,
            "range_semantics": (
                "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY"
            ),
        })

    return {
        "model_version": MODEL_VERSION,
        "status": (
            "SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED"
            if not initial_known
            else "SENSITIVITY_ONLY"
        ),
        "scenario_semantics": "LOW_HIGH_ENDPOINT_GRID_NOT_PROBABILITY_OR_CONFIDENCE_INTERVAL",
        "range_semantics": (
            "MIN_MAX_OF_TESTED_LOW_HIGH_CORNER_SCENARIOS_ONLY_NOT_PROVEN_BOUNDS"
        ),
        "corner_scenario_grid": {
            "parameter_values": "LOW_AND_HIGH_ENDPOINTS",
            "interior_parameter_values_evaluated": False,
            "continuous_parameter_space_extrema_guaranteed": False,
            "note": (
                "The reported minima and maxima summarize only the evaluated "
                "corner combinations. Nonlinear interactions can produce "
                "interior extrema that this grid does not establish."
            ),
        },
        "forecast_source_id": forecast_source_id,
        "effective_rainfall_bound_method": "BOUNDED_INTERVAL_NOT_EFFECTIVE_RAINFALL_POINT_ESTIMATE",
        "crop_code": crop_code.strip().upper(),
        "crop_reference_sources": crop_sources,
        "climate_adjusted_kc_context_supplied": climate_adjusted_crop_coefficients is not None,
        "climate_adjusted_kc_context_applied": any(
            item["kc_adjustment_status"] in {
                "MID_SEASON_KCMID_CLIMATE_ADJUSTED",
                "LATE_SEASON_KC_TRAJECTORY_CLIMATE_ADJUSTED",
                "LATE_SEASON_KCMID_ADJUSTED_KCEND_UNCHANGED_NO_ADJUSTMENT_REQUIRED",
            }
            for item in kc_ranges
        ),
        "climate_adjusted_kc_reference_edition": (
            "FAO56_REVISED_2025"
            if any(
                item["kc_source_id"] == "FAO56_REV1_2025_STAGE_CLIMATE_ADJUSTED_REFERENCE"
                for item in kc_ranges
            )
            else None
        ),
        "crop_p_at_etc_5": crop["p_at_etc_5"],
        "soil_water_capacity_source_ids": taw_sources,
        "initial_depletion_source_ids": initial_sources,
        "initial_state_range_supplied": initial_known,
        "initial_depletion_range_mm": {
            "min": round(initial_min, 4),
            "max": round(initial_max, 4),
        },
        "total_available_water_range_mm": {
            "min": round(taw_min, 4),
            "max": round(taw_max, 4),
        },
        "scenario_count": scenario_count,
        "valid_scenario_count": valid_scenario_count,
        "excluded_scenario_count": excluded_scenario_count,
        "daily": daily_results,
        "operational_recommendation_allowed": False,
        "irrigation_instruction": None,
        "limitations": [
            "This is a deterministic low/high corner-scenario sensitivity analysis, not a probability distribution or confidence interval.",
            "Reported minima and maxima cover only tested low/high corner combinations; they are not proven outer bounds over the continuous parameter space, and interior extrema may exist.",
            "SoilGrids-derived TAW is a static potential capacity reference and does not establish the current stage-specific root-zone water store.",
            "Without a valid current depletion state, the model spans the full 0..TAW range and cannot determine whether irrigation is needed.",
            "Climate-adjusted Kc_mid and Kc_end are applied only to their matching resolved growth stages and only when the corresponding complete stage climate evidence is supplied; otherwise tabulated reference Kc remains in use.",
            "Climate-adjusted Kc remains a non-operational reference envelope based on gridded ERA5 reanalysis and FAO crop-height references, not local field calibration.",
            "Effective rainfall is bounded from zero to raw forecast precipitation or supplied as a separately sourced bound; raw rainfall is never treated as effective rainfall.",
            "Unlogged irrigation cannot be inferred. A missing operation log is represented as zero recorded irrigation, not proof that no irrigation occurred.",
            "Logged gross irrigation depth is bounded from zero to the reported amount only for measured quantities; estimated or unquantified irrigation uses the full 0..TAW bound because its amount is not independently measured.",
            "Estimated rainfall observations are retained but not promoted to measured rainfall bounds; the model forecast rainfall interval remains in use.",
            "The model omits runoff, deep percolation, capillary rise, salinity, layered hydraulic flow and partial wetting.",
            "Agreement across endpoint scenarios is not field validation and never releases an irrigation instruction.",
        ],
    }
