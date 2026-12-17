from crop_stage_kc_adjustment import build_crop_stage_kc_adjustment


def stage_context(mid_status="COMPLETE_STAGE_PERIOD", late_status="PROVISIONAL_STAGE_TO_DATE"):
    return {
        "mid_season": {
            "status": mid_status,
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "stage_period": {
                "start_date": "2026-03-12",
                "observed_through_date": "2026-04-20",
            },
            "stage_mean_inputs": {
                "relative_humidity_2m_min_stage_mean_percent": 30.0,
                "wind_speed_10m_mean_stage_mean_m_s": 2.5,
            } if mid_status == "COMPLETE_STAGE_PERIOD" else None,
            "provisional_stage_to_date_means": {
                "relative_humidity_2m_min_stage_mean_percent": 30.0,
                "wind_speed_10m_mean_stage_mean_m_s": 2.5,
            } if mid_status == "PROVISIONAL_STAGE_TO_DATE" else None,
        },
        "late_season": {
            "status": late_status,
            "source_id": "open_meteo_era5_seamless_reanalysis",
            "stage_period": {
                "start_date": "2026-04-21",
                "observed_through_date": "2026-04-25",
            },
            "stage_mean_inputs": {
                "relative_humidity_2m_min_stage_mean_percent": 40.0,
                "wind_speed_10m_mean_stage_mean_m_s": 3.0,
            } if late_status == "COMPLETE_STAGE_PERIOD" else None,
            "provisional_stage_to_date_means": {
                "relative_humidity_2m_min_stage_mean_percent": 40.0,
                "wind_speed_10m_mean_stage_mean_m_s": 3.0,
            } if late_status == "PROVISIONAL_STAGE_TO_DATE" else None,
        },
        "operational_use_allowed": False,
    }


def test_tomato_uses_complete_mid_mean_and_provisional_late_mean_separately():
    result = build_crop_stage_kc_adjustment("TOMATO", stage_context())

    assert result["status"] == "PARTIAL_OR_PROVISIONAL_REFERENCE_ADJUSTMENT"
    assert result["kc_mid"]["status"] == "COMPLETE_STAGE_MEAN_ADJUSTMENT"
    assert result["kc_mid"]["adjusted_range"] is not None
    assert result["kc_mid"]["source_id"] == "open_meteo_era5_seamless_reanalysis"
    assert result["kc_end"]["status"] == "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
    assert result["kc_end"]["adjusted_range"] is not None
    assert result["kc_end"]["climate_period_status"] == "PROVISIONAL_STAGE_TO_DATE"
    assert result["operational_use_allowed"] is False


def test_tomato_can_expose_provisional_mid_and_late_coefficients_without_claiming_completion():
    result = build_crop_stage_kc_adjustment(
        "TOMATO",
        stage_context(
            mid_status="PROVISIONAL_STAGE_TO_DATE",
            late_status="PROVISIONAL_STAGE_TO_DATE",
        ),
    )

    assert result["kc_mid"]["status"] == "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
    assert result["kc_end"]["status"] == "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
    assert result["status"] == "PARTIAL_OR_PROVISIONAL_REFERENCE_ADJUSTMENT"


def test_missing_mid_stage_mean_does_not_block_independent_late_kc_end_adjustment():
    context = stage_context(mid_status="CROP_STAGE_HAS_NOT_STARTED")
    result = build_crop_stage_kc_adjustment("TOMATO", context)

    assert result["kc_mid"]["status"] == "STAGE_CLIMATE_MEAN_UNAVAILABLE"
    assert result["kc_mid"]["adjusted_range"] is None
    assert result["kc_end"]["status"] == "PROVISIONAL_STAGE_TO_DATE_ADJUSTMENT"
    assert result["kc_end"]["adjusted_range"] is not None
    assert result["status"] == "PARTIAL_OR_PROVISIONAL_REFERENCE_ADJUSTMENT"


def test_crop_with_height_outside_mid_season_fao56_domain_is_not_clamped():
    result = build_crop_stage_kc_adjustment("DATE_PALM", stage_context())

    assert result["kc_mid"]["status"] == "OUTSIDE_FAO56_DOMAIN_OR_INVALID_INPUT"
    assert result["kc_mid"]["adjusted_range"] is None
    assert result["operational_use_allowed"] is False


def test_missing_stage_climate_context_does_not_produce_adjusted_kc():
    context = {
        "mid_season": {"status": "CROP_STAGE_HAS_NOT_STARTED"},
        "late_season": {"status": "CROP_STAGE_HAS_NOT_STARTED"},
        "operational_use_allowed": False,
    }
    result = build_crop_stage_kc_adjustment("TOMATO", context)

    assert result["status"] == "UNAVAILABLE"
    assert result["kc_mid"]["adjusted_range"] is None
    assert result["kc_end"]["adjusted_range"] is None


def test_non_operational_context_flag_is_required():
    context = stage_context()
    context["operational_use_allowed"] = True
    result = build_crop_stage_kc_adjustment("TOMATO", context)

    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "STAGE_CLIMATE_CONTEXT_NOT_MARKED_NON_OPERATIONAL"


def test_unknown_crop_returns_explicit_unavailable_state():
    result = build_crop_stage_kc_adjustment("UNKNOWN_CROP", stage_context())
    assert result["status"] == "UNAVAILABLE"
    assert result["reason"] == "CROP_NOT_IN_REFERENCE_CATALOGUE"
