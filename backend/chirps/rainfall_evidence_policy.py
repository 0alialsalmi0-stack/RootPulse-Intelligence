"""Fail-closed multi-provider rainfall evidence availability policy.

This module evaluates whether independent rainfall products are available for
the same time window. It never merges, averages, relabels, or fills one
provider's series with another provider's values.
"""
from __future__ import annotations

from typing import Any


RAINFALL_SOURCE_IDS = (
    "chirps_v3",
    "nasa_power_historical",
    "open_meteo_era5_historical",
)
EXPECTED_PROVIDER_SOURCE_IDS = {
    "chirps_v3": "chirps_v3",
    "nasa_power_historical": "nasa_power_daily",
    "open_meteo_era5_historical": "open_meteo_era5_seamless_reanalysis",
}
MIN_DISTINCT_RAINFALL_SOURCES = 2
MIN_INDEPENDENT_RAINFALL_LINEAGES = 2


def summarize_multi_source_rainfall(sources: dict[str, Any]) -> dict[str, Any]:
    """Require two distinct, complete provider streams over one common period."""
    accepted: list[dict[str, str]] = []
    rejected: dict[str, str] = {}

    for source_id in RAINFALL_SOURCE_IDS:
        result = sources.get(source_id)
        if not isinstance(result, dict):
            rejected[source_id] = "MISSING_SOURCE_RESULT"
            continue

        status = result.get("status")
        if result.get("source_id") != EXPECTED_PROVIDER_SOURCE_IDS[source_id]:
            rejected[source_id] = "PROVIDER_IDENTITY_MISMATCH"
            continue
        if source_id == "chirps_v3" and (
            result.get("product") != "rnl"
            or result.get("daily_disaggregation_source") != "ECMWF ERA5 reanalysis"
        ):
            rejected[source_id] = "UNEXPECTED_CHIRPS_DAILY_LINEAGE"
            continue

        if result.get("precipitation_unit") != "mm/day" or result.get("time_standard") != "UTC":
            rejected[source_id] = "INCOMPATIBLE_UNIT_OR_TIME_STANDARD"
            continue

        record_count = result.get("record_count")
        valid_count = result.get("valid_precipitation_record_count")
        if (
            isinstance(record_count, bool) or not isinstance(record_count, int)
            or record_count < 3
            or isinstance(valid_count, bool) or not isinstance(valid_count, int)
            or valid_count != record_count
        ):
            rejected[source_id] = "INCOMPLETE_PRECIPITATION_RECORDS"
            continue

        allowed_status = (
            status == "COARSE_CONTEXT_ONLY"
            if source_id == "chirps_v3"
            else status == "PASSED"
        )
        if not allowed_status:
            rejected[source_id] = str(status or "MISSING_STATUS")
            continue

        start_date = result.get("start_date")
        end_date = result.get("end_date")
        if not isinstance(start_date, str) or not isinstance(end_date, str) or not start_date or not end_date:
            rejected[source_id] = "MISSING_DATE_RANGE"
            continue

        if result.get("parcel_average_supported") is not False:
            rejected[source_id] = "POINT_GRID_NOT_EXPLICITLY_NON_PARCEL"
            continue

        lineage_family = {
            "chirps_v3": "ERA5_DAILY_DISAGGREGATION",
            "nasa_power_historical": "NASA_POWER_PRECTOTCORR",
            "open_meteo_era5_historical": "ERA5_DAILY_DISAGGREGATION",
        }[source_id]
        accepted.append({
            "source_id": source_id,
            "lineage_family": lineage_family,
            "start_date": start_date,
            "end_date": end_date,
        })

    lineage_families = {item["lineage_family"] for item in accepted}
    if len(accepted) < MIN_DISTINCT_RAINFALL_SOURCES:
        status = "SINGLE_SOURCE_DEGRADED" if accepted else "UNAVAILABLE"
        common_window = None
    else:
        windows = {(item["start_date"], item["end_date"]) for item in accepted}
        if len(windows) != 1:
            status = "INCOMPATIBLE_TIME_WINDOWS"
            common_window = None
        elif len(lineage_families) < MIN_INDEPENDENT_RAINFALL_LINEAGES:
            status = "SINGLE_LINEAGE_DEGRADED"
            common_window = None
        else:
            chirps_available = any(item["source_id"] == "chirps_v3" for item in accepted)
            status = (
                "MULTI_SOURCE_AVAILABLE"
                if chirps_available
                else "MULTI_SOURCE_AVAILABLE_WITH_CHIRPS_DEGRADED"
            )
            common_window = {
                "start_date": accepted[0]["start_date"],
                "end_date": accepted[0]["end_date"],
            }

    chirps_available = any(item["source_id"] == "chirps_v3" for item in accepted)
    return {
        "status": status,
        "minimum_distinct_sources": MIN_DISTINCT_RAINFALL_SOURCES,
        "minimum_independent_lineages": MIN_INDEPENDENT_RAINFALL_LINEAGES,
        "available_distinct_source_count": len(accepted),
        "available_independent_lineage_count": len(lineage_families),
        "available_sources": accepted,
        "rejected_sources": rejected,
        "common_time_window": common_window,
        "common_calendar_date_range": common_window,
        "daily_observation_window_equivalence": (
            "NOT_ASSERTED_CHIRPS_DAILY_IS_PENTAD_DISAGGREGATED"
            if chirps_available else "UTC_DAILY_WINDOWS"
        ),
        "daily_cross_provider_value_comparison_performed": False,
        "provider_values_merged": False,
        "provider_values_averaged": False,
        "missing_values_filled_from_other_provider": False,
        "provider_identity_and_lineage_preserved": True,
        "raw_precipitation_is_effective_rainfall": False,
        "operational_irrigation_recommendation_allowed": False,
        "scientific_note": (
            "Availability means distinct products with at least two non-overlapping lineage families exist for the same calendar-date labels. "
            "CHIRPS daily labels are pentad-disaggregated and are not asserted to be uniform observation windows. "
            "This check does not compare or validate values, establish local accuracy, parcel-scale "
            "support, effective rainfall, or permission to issue irrigation advice."
        ),
    }
