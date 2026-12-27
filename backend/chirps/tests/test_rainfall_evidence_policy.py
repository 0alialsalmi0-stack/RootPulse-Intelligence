from rainfall_evidence_policy import summarize_multi_source_rainfall


def source(status, source_id, *, start="2025-11-01", end="2025-11-03"):
    return {
        "status": status,
        "source_id": {
            "chirps_v3": "chirps_v3",
            "nasa_power_historical": "nasa_power_daily",
            "open_meteo_era5_historical": "open_meteo_era5_seamless_reanalysis",
        }.get(source_id, source_id),
        "record_count": 3,
        "valid_precipitation_record_count": 3,
        "precipitation_unit": "mm/day",
        "time_standard": "UTC",
        "start_date": start,
        "end_date": end,
        "parcel_average_supported": False,
        **({
            "product": "rnl",
            "daily_disaggregation_source": "ECMWF ERA5 reanalysis",
        } if source_id == "chirps_v3" else {}),
    }


def test_two_independent_historical_sources_allow_context_when_chirps_is_down():
    result = summarize_multi_source_rainfall({
        "chirps_v3": {"status": "UNAVAILABLE"},
        "nasa_power_historical": source("PASSED", "nasa_power_historical"),
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "MULTI_SOURCE_AVAILABLE_WITH_CHIRPS_DEGRADED"
    assert result["available_distinct_source_count"] == 2
    assert result["daily_observation_window_equivalence"] == "UTC_DAILY_WINDOWS"
    assert result["provider_values_merged"] is False
    assert result["provider_values_averaged"] is False
    assert result["missing_values_filled_from_other_provider"] is False
    assert result["operational_irrigation_recommendation_allowed"] is False


def test_chirps_plus_one_independent_provider_is_multi_source():
    result = summarize_multi_source_rainfall({
        "chirps_v3": source("COARSE_CONTEXT_ONLY", "chirps_v3"),
        "nasa_power_historical": source("PASSED", "nasa_power_historical"),
    })
    assert result["status"] == "MULTI_SOURCE_AVAILABLE"
    assert result["available_distinct_source_count"] == 2
    assert result["daily_observation_window_equivalence"] == (
        "NOT_ASSERTED_CHIRPS_DAILY_IS_PENTAD_DISAGGREGATED"
    )


def test_one_source_is_degraded_not_accepted_as_redundant():
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": source("PASSED", "nasa_power_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["available_distinct_source_count"] == 1


def test_no_source_is_unavailable():
    result = summarize_multi_source_rainfall({})
    assert result["status"] == "UNAVAILABLE"
    assert result["available_distinct_source_count"] == 0


def test_different_time_windows_are_not_compared_as_one_period():
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": source("PASSED", "nasa_power_historical"),
        "open_meteo_era5_historical": source(
            "PASSED", "open_meteo_era5_historical",
            start="2025-11-02", end="2025-11-04",
        ),
    })
    assert result["status"] == "INCOMPATIBLE_TIME_WINDOWS"
    assert result["common_time_window"] is None


def test_missing_non_parcel_support_flag_is_rejected():
    invalid = source("PASSED", "nasa_power_historical")
    invalid.pop("parcel_average_supported")
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": invalid,
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["rejected_sources"]["nasa_power_historical"] == "POINT_GRID_NOT_EXPLICITLY_NON_PARCEL"

def test_provider_identity_mismatch_is_rejected():
    invalid = source("PASSED", "nasa_power_historical")
    invalid["source_id"] = "open_meteo_era5_seamless_reanalysis"
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": invalid,
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["rejected_sources"]["nasa_power_historical"] == "PROVIDER_IDENTITY_MISMATCH"


def test_partial_precipitation_records_are_rejected():
    invalid = source("PASSED", "nasa_power_historical")
    invalid["valid_precipitation_record_count"] = 2
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": invalid,
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["rejected_sources"]["nasa_power_historical"] == "INCOMPLETE_PRECIPITATION_RECORDS"

def test_chirps_rnl_and_era5_reanalysis_are_not_counted_as_two_independent_lineages():
    result = summarize_multi_source_rainfall({
        "chirps_v3": source("COARSE_CONTEXT_ONLY", "chirps_v3"),
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "SINGLE_LINEAGE_DEGRADED"
    assert result["available_distinct_source_count"] == 2
    assert result["available_independent_lineage_count"] == 1

def test_mixed_units_or_local_day_boundaries_are_rejected():
    invalid = source("PASSED", "nasa_power_historical")
    invalid["time_standard"] = "Asia/Aden"
    result = summarize_multi_source_rainfall({
        "nasa_power_historical": invalid,
        "open_meteo_era5_historical": source("PASSED", "open_meteo_era5_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["rejected_sources"]["nasa_power_historical"] == "INCOMPATIBLE_UNIT_OR_TIME_STANDARD"

def test_unavailable_provider_is_reported_as_unavailable_not_identity_mismatch():
    result = summarize_multi_source_rainfall({
        "chirps_v3": {"status": "UNAVAILABLE"},
        "nasa_power_historical": source("PASSED", "nasa_power_historical"),
    })
    assert result["status"] == "SINGLE_SOURCE_DEGRADED"
    assert result["rejected_sources"]["chirps_v3"] == "UNAVAILABLE"
