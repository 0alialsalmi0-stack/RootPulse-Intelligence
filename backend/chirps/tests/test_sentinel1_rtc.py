import numpy as np
import pytest

from sentinel1_rtc import summarize_sentinel1_rtc


def arrays():
    return (
        np.full((5, 5), -10.0),
        np.full((5, 5), -17.0),
        np.full((5, 5), 35.0),
        np.ones((5, 5), dtype=bool),
    )


def test_rejects_uncalibrated_grd():
    vv, vh, angle, mask = arrays()
    with pytest.raises(ValueError, match="RTC"):
        summarize_sentinel1_rtc(
            vv, vh, angle, mask,
            processing_level="GRD",
            calibration="SIGMA0",
            terrain_corrected=False,
        )


def test_requires_calibration_and_terrain_correction():
    vv, vh, angle, mask = arrays()
    with pytest.raises(ValueError, match="calibration"):
        summarize_sentinel1_rtc(
            vv, vh, angle, mask,
            processing_level="RTC",
            calibration="RAW",
            terrain_corrected=True,
        )


def test_summarizes_only_validated_rtc_backscatter():
    vv, vh, angle, mask = arrays()
    result = summarize_sentinel1_rtc(
        vv, vh, angle, mask,
        processing_level="RTC",
        calibration="SIGMA0",
        terrain_corrected=True,
    )
    assert result["status"] == "USABLE_RTC_BACKSCATTER_SUMMARY"
    assert result["vv_median_db"] == -10
    assert result["vh_minus_vv_median_db"] == -7
    assert result["soil_moisture_estimated"] is False
    assert result["operational_recommendation_allowed"] is False
