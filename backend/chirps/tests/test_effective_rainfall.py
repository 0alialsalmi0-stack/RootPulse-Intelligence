import pytest

from effective_rainfall import estimate_monthly_effective_rainfall


@pytest.mark.parametrize("raw,expected", [
    (0, 0),
    (10, 0),
    (35, 11),
    (75, 35),
    (90, 47),
    (100, 55),
])
def test_fao_aglw_monthly_effective_rainfall(raw, expected):
    result = estimate_monthly_effective_rainfall(raw, 2.0)
    assert result["effective_rainfall_mm"] == pytest.approx(expected)
    assert result["quality"] == "ESTIMATED"
    assert result["temporal_resolution"] == "monthly"
    assert result["operational_recommendation_allowed"] is False


@pytest.mark.parametrize("raw,slope", [(-1, 2), (float("nan"), 2), (20, 5.1), (20, -0.1)])
def test_rejects_invalid_or_out_of_scope_inputs(raw, slope):
    with pytest.raises(ValueError):
        estimate_monthly_effective_rainfall(raw, slope)


def test_rejects_daily_or_unknown_method():
    with pytest.raises(ValueError):
        estimate_monthly_effective_rainfall(20, 2, method="DAILY")
