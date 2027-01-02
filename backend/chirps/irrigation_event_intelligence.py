"""Conservative screening for possible irrigation-response windows.

This engine never confirms a real irrigation event from remote sensing alone.
It separates recorded farm operations from remotely inferred surface-change
coincidences and requires time-aligned radar, optical and rainfall evidence.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
from typing import Any


MAX_OPTICAL_PAIRING_DAYS = 5


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _instant(value: Any) -> datetime | None:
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


def _finite(value: Any, minimum: float | None = None,
            maximum: float | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if minimum is not None and number < minimum:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


def _remote_observations(value: Any, source: str) -> list[dict]:
    if not isinstance(value, list):
        return []
    output = []
    for row in value:
        item = _mapping(row)
        acquired = _instant(item.get("acquired_at"))
        if acquired is None:
            continue
        if source == "sentinel1":
            vv = _finite(item.get("gamma0_vv_db_median"), minimum=-80, maximum=20)
            vh = _finite(item.get("gamma0_vh_db_median"), minimum=-80, maximum=20)
            count = item.get("valid_pixel_count")
            fraction = _finite(item.get("valid_pixel_fraction"), minimum=0, maximum=1)
            if (
                vv is None or vh is None
                or isinstance(count, bool) or not isinstance(count, int) or count < 25
                or fraction is None or fraction < 0.25
            ):
                continue
            output.append({
                "date": acquired.date().isoformat(),
                "acquired_at": acquired.isoformat().replace("+00:00", "Z"),
                "item_id": str(item.get("item_id") or ""),
                "gamma0_vv_db_median": vv,
                "gamma0_vh_db_median": vh,
                "valid_pixel_count": count,
                "valid_pixel_fraction": fraction,
                "source_id": "copernicus_sentinel_1_grd_gamma0_terrain",
                "evidence_class": "DERIVED_PRODUCT",
            })
        else:
            ndmi = _finite(item.get("ndmi"), minimum=-1, maximum=1)
            count = item.get("valid_pixel_count")
            fraction = _finite(item.get("valid_pixel_fraction"), minimum=0, maximum=1)
            if (
                ndmi is None
                or isinstance(count, bool) or not isinstance(count, int) or count < 25
                or fraction is None or fraction < 0.25
            ):
                continue
            output.append({
                "date": acquired.date().isoformat(),
                "acquired_at": acquired.isoformat().replace("+00:00", "Z"),
                "item_id": str(item.get("item_id") or ""),
                "ndmi": ndmi,
                "valid_pixel_count": count,
                "valid_pixel_fraction": fraction,
                "source_id": "copernicus_sentinel_2_l2a",
                "evidence_class": "DERIVED_PRODUCT",
            })
    # Multiple scenes can fall on the same calendar date. Select one
    # deterministically by valid support; do not let duplicate acquisitions
    # overweight a temporal comparison or create zero-duration event windows.
    selected: dict[str, dict] = {}
    scores: dict[str, tuple] = {}
    for item in output:
        day = item["date"]
        score = (
            item["valid_pixel_fraction"],
            item["valid_pixel_count"],
            item["acquired_at"],
            item["item_id"],
        )
        if day not in scores or score > scores[day]:
            selected[day] = item
            scores[day] = score
    output = list(selected.values())
    output.sort(key=lambda item: (item["acquired_at"], item["item_id"]))
    return output


def _nearest_optical(observations: list[dict], target: date) -> dict | None:
    candidates = []
    for item in observations:
        day = _day(item.get("date"))
        if day is None:
            continue
        distance = abs((day - target).days)
        if distance <= MAX_OPTICAL_PAIRING_DAYS:
            candidates.append((distance, day, item))
    if not candidates:
        return None
    # Prefer the nearest acquisition; for equal distance prefer the earlier date
    # for deterministic selection.
    return sorted(candidates, key=lambda row: (row[0], row[1], row[2].get("item_id", "")))[0][2]


def _daily_values(rows: Any, unit: str) -> dict[date, float]:
    """Return unambiguous daily values; conflicting duplicates remain unknown."""
    result: dict[date, float] = {}
    ambiguous: set[date] = set()
    if not isinstance(rows, list):
        return result
    for row in rows:
        item = _mapping(row)
        day = _day(item.get("date"))
        value = _finite(item.get("value"), minimum=0)
        if day is None or value is None or item.get("unit") != unit or day in ambiguous:
            continue
        if day in result and result[day] != value:
            # Without a provider timestamp/version there is no defensible way
            # to choose between conflicting values for the same source/date.
            result.pop(day, None)
            ambiguous.add(day)
            continue
        result[day] = value
    return result


def _recorded_operations(operations: Any, plot_id: str) -> dict:
    recorded_irrigation = []
    recorded_rainfall = []
    if not isinstance(operations, list):
        operations = []
    for value in operations:
        operation = _mapping(value)
        if str(operation.get("plot_id") or "") != plot_id:
            continue
        occurred = _instant(operation.get("occurred_at"))
        operation_type = operation.get("type")
        if occurred is None:
            continue
        if operation_type not in {"IRRIGATION", "OBSERVED_RAINFALL"}:
            continue
        row = {
            "occurred_at": occurred.isoformat().replace("+00:00", "Z"),
            "operation_type": operation_type,
            "quantity_basis": operation.get("quantity_basis"),
            "water_depth_mm": _finite(operation.get("water_depth_mm"), minimum=0),
            "source_reference": operation.get("source_reference"),
            "evidence_class": "OBSERVED",
            "quantity_evidence_class": (
                "OBSERVED" if operation.get("quantity_basis") == "MEASURED"
                else "ESTIMATED" if operation.get("quantity_basis") == "ESTIMATED"
                else None
            ),
            "operator_record_not_independently_verified": True,
        }
        if operation_type == "IRRIGATION":
            recorded_irrigation.append(row)
        else:
            recorded_rainfall.append(row)
    recorded_irrigation.sort(key=lambda row: row["occurred_at"])
    recorded_rainfall.sort(key=lambda row: row["occurred_at"])
    return {
        "irrigation": recorded_irrigation,
        "rainfall": recorded_rainfall,
    }


def build_irrigation_event_intelligence(
    *,
    plot_id: str,
    sentinel1_observations: Any,
    sentinel2_observations: Any,
    historical_precipitation: Any,
    historical_et0: Any,
    operations: Any = None,
) -> dict:
    """Return unconfirmed change windows and explicit operation-log records."""
    recorded = _recorded_operations(operations, plot_id)
    radar = _remote_observations(sentinel1_observations, "sentinel1")
    optical = _remote_observations(sentinel2_observations, "sentinel2")
    rain = _daily_values(historical_precipitation, "mm/day")
    et0 = _daily_values(historical_et0, "mm/day")
    windows = []

    for previous, current in zip(radar, radar[1:]):
        start_day = _day(previous.get("date"))
        end_day = _day(current.get("date"))
        if start_day is None or end_day is None or end_day <= start_day:
            continue
        optical_before = _nearest_optical(optical, start_day)
        optical_after = _nearest_optical(optical, end_day)
        base = {
            "window_start_date": start_day.isoformat(),
            "window_end_date": end_day.isoformat(),
            "status": "NOT_ASSESSED",
            "event_class": "UNRESOLVED",
            "probability": None,
            "confirmed_irrigation_event": False,
            "operational_recommendation_allowed": False,
            "evidence_for": [],
            "evidence_against_or_alternatives": [],
        }
        if optical_before is None or optical_after is None:
            base["reason"] = "TIME_ALIGNED_SENTINEL2_OBSERVATIONS_MISSING"
            windows.append(base)
            continue

        before_day = _day(optical_before.get("date"))
        after_day = _day(optical_after.get("date"))
        if before_day is None or after_day is None:
            base["reason"] = "OPTICAL_ACQUISITION_DATE_INVALID"
            windows.append(base)
            continue
        if after_day <= before_day:
            base["reason"] = "OPTICAL_OBSERVATIONS_DO_NOT_BRACKET_A_POSITIVE_TIME_INTERVAL"
            windows.append(base)
            continue

        radar_delta_vv = (
            current["gamma0_vv_db_median"] - previous["gamma0_vv_db_median"]
        )
        radar_delta_vh = (
            current["gamma0_vh_db_median"] - previous["gamma0_vh_db_median"]
        )
        ndmi_delta = optical_after["ndmi"] - optical_before["ndmi"]
        # The ERA5 daily record must cover every calendar day after the
        # previous radar acquisition through the current one. Missing dates
        # remain unknown; they are never converted to zero rainfall.
        required_days = [
            start_day + timedelta(days=offset)
            for offset in range(1, (end_day - start_day).days + 1)
        ]
        rainfall_coverage_complete = bool(required_days) and all(day in rain for day in required_days)
        rainfall_total = (
            sum(rain[day] for day in required_days)
            if rainfall_coverage_complete else None
        )
        et0_coverage_complete = bool(required_days) and all(day in et0 for day in required_days)
        et0_total = (
            sum(et0[day] for day in required_days)
            if et0_coverage_complete else None
        )
        supporting = {
            "sentinel1_delta_gamma0_vv_db": round(radar_delta_vv, 6),
            "sentinel1_delta_gamma0_vh_db": round(radar_delta_vh, 6),
            "sentinel2_delta_ndmi": round(ndmi_delta, 6),
            "sentinel1_before_date": start_day.isoformat(),
            "sentinel1_after_date": end_day.isoformat(),
            "sentinel2_before_date": before_day.isoformat(),
            "sentinel2_after_date": after_day.isoformat(),
            "radar_before_item_id": previous.get("item_id"),
            "radar_after_item_id": current.get("item_id"),
            "optical_before_item_id": optical_before.get("item_id"),
            "optical_after_item_id": optical_after.get("item_id"),
        }
        base["surface_change"] = supporting
        base["rainfall_context"] = {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "ESTIMATED",
            "coverage_complete": rainfall_coverage_complete,
            "daily_record_count": len(required_days) if rainfall_coverage_complete else sum(day in rain for day in required_days),
            "raw_precipitation_total_mm": round(rainfall_total, 3) if rainfall_total is not None else None,
            "is_effective_rainfall": False,
        }
        base["evaporative_demand_context"] = {
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "evidence_class": "MODEL_ESTIMATE",
            "coverage_complete": et0_coverage_complete,
            "reference_et0_total_mm": round(et0_total, 3) if et0_total is not None else None,
        }
        irrigation_ops_in_window = [
            item for item in recorded["irrigation"]
            if start_day < _day(item.get("occurred_at")) <= end_day
        ]
        recorded_rain_in_window = [
            item for item in recorded["rainfall"]
            if start_day < _day(item.get("occurred_at")) <= end_day
        ]
        base["recorded_irrigation_operation_in_window"] = bool(irrigation_ops_in_window)
        base["recorded_irrigation_operations_in_window"] = irrigation_ops_in_window
        # Operation records are individual rainfall events; sum distinct
        # recorded depths in the interval instead of retaining only the largest.
        recorded_rain_mm = sum(
            item["water_depth_mm"] for item in recorded_rain_in_window
            if item.get("water_depth_mm") is not None
        )
        base["rainfall_context"]["recorded_farm_rainfall_mm"] = recorded_rain_mm
        base["rainfall_context"]["recorded_rainfall_operations_in_window"] = recorded_rain_in_window

        if not rainfall_coverage_complete:
            base["reason"] = "DAILY_RAINFALL_COVERAGE_INCOMPLETE"
            base["evidence_against_or_alternatives"].append(
                "Rainfall absence cannot be established because one or more days are missing."
            )
        elif (rainfall_total is not None and rainfall_total > 0) or recorded_rain_mm > 0:
            base["status"] = "ALTERNATIVE_RAINFALL_PRESENT"
            base["event_class"] = "UNRESOLVED_RAINFALL_OR_IRRIGATION"
            base["reason"] = "RAINFALL_CAN_EXPLAIN_PART_OR_ALL_OF_THE_SURFACE_CHANGE"
            if rainfall_total is not None and rainfall_total > 0:
                base["evidence_against_or_alternatives"].append(
                    "ERA5 reports non-zero raw precipitation during the interval; it is not effective rainfall."
                )
            if recorded_rain_mm > 0:
                base["evidence_against_or_alternatives"].append(
                    "A plot-specific recorded rainfall operation overlaps the interval."
                )
        elif radar_delta_vv > 0 and radar_delta_vh > 0 and ndmi_delta > 0:
            base["status"] = "POTENTIAL_IRRIGATION_RESPONSE_SCREEN"
            base["event_class"] = "POTENTIAL_IRRIGATION_RESPONSE_UNCONFIRMED"
            base["reason"] = "COINCIDENT_POSITIVE_RADAR_AND_OPTICAL_SURFACE_CHANGES_WITH_ZERO_ERA5_PRECIPITATION"
            base["evidence_for"] = [
                "Terrain-corrected Sentinel-1 VV and VH median backscatter both increased.",
                "Sentinel-2 NDMI increased across the paired acquisition window.",
                "ERA5 daily raw precipitation records are complete and report zero precipitation in the interval.",
            ]
            base["evidence_against_or_alternatives"] = [
                "Backscatter also responds to roughness, vegetation, acquisition geometry and processing conditions.",
                "NDMI also responds to canopy structure, phenology, atmospheric residue and mixed pixels.",
                "ERA5 grid rainfall can miss localized rainfall; zero reanalysis precipitation is not proof of no rain.",
            ]
        else:
            base["status"] = "NO_COINCIDENT_POSITIVE_SURFACE_CHANGE"
            base["event_class"] = "NO_IRRIGATION_RESPONSE_SCREEN"
            base["reason"] = "RADAR_AND_OPTICAL_CHANGE_DIRECTIONS_DO_NOT_FORM_THE_CONSERVATIVE_COINCIDENCE_PATTERN"
            base["evidence_against_or_alternatives"] = [
                "The conservative positive-change coincidence pattern was not present."
            ]
        base["time_window_is_an_interval_not_an_event_timestamp"] = True
        base["probability"] = None
        base["confirmed_irrigation_event"] = False
        base["operational_recommendation_allowed"] = False
        windows.append(base)

    if not radar or not optical:
        overall_status = "NOT_ASSESSED"
        reason = "INSUFFICIENT_SENTINEL1_OR_SENTINEL2_TEMPORAL_OBSERVATIONS"
    elif len(radar) < 2:
        overall_status = "NOT_ASSESSED"
        reason = "AT_LEAST_TWO_DISTINCT_SENTINEL1_ACQUISITIONS_ARE_REQUIRED"
    elif not windows:
        overall_status = "NOT_ASSESSED"
        reason = "NO_VALID_BRACKETED_REMOTE_SENSING_WINDOW"
    elif any(item["status"] == "POTENTIAL_IRRIGATION_RESPONSE_SCREEN" for item in windows):
        overall_status = "POTENTIAL_RESPONSE_SCREEN_AVAILABLE"
        reason = None
    else:
        overall_status = "NO_CONFIRMED_IRRIGATION_EVENT"
        reason = "ALL_AVAILABLE_WINDOWS_REMAIN_UNRESOLVED_OR_LACK_THE_COINCIDENT_SCREEN_PATTERN"

    evidence_classes = ["DERIVED_PRODUCT", "ESTIMATED"]
    all_operations = recorded["irrigation"] + recorded["rainfall"]
    if any(item.get("quantity_basis") == "MEASURED" for item in all_operations):
        evidence_classes.append("OBSERVED")

    return {
        "engine_id": "IRRIGATION_EVENT_INTELLIGENCE",
        "engine_version": "0.1.0-screening",
        "status": overall_status,
        "reason": reason,
        "event_windows": windows,
        "recorded_irrigation_operations": recorded["irrigation"],
        "recorded_rainfall_operations": recorded["rainfall"],
        "recorded_operations_are_not_remote_detections": True,
        "remote_sensing_event_is_confirmed": False,
        "probability": None,
        "diagnosis_or_operational_order": False,
        "evidence_classes": evidence_classes,
        "limitations": [
            "The screen requires paired Sentinel-1 and Sentinel-2 acquisitions and complete ERA5 daily rainfall coverage.",
            "Positive coincident surface changes are not proof that irrigation occurred.",
            "No locally calibrated event threshold, event probability or timing precision is claimed.",
            "The event window is bounded by acquisitions, not an exact irrigation timestamp.",
            "Rainfall, vegetation change, roughness, soil background, acquisition geometry and mixed pixels remain alternative explanations.",
            "Farmer/operator operation logs are displayed as recorded events, not independently verified detections.",
        ],
        "operational_recommendation_allowed": False,
    }
