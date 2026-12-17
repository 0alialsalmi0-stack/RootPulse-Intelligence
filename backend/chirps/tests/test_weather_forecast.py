from datetime import datetime, timedelta, timezone

import pytest
import requests

from weather_forecast import (
    SQLiteForecastCache,
    WeatherForecastError,
    _aggregate_hourly_climate_inputs,
    get_forecast,
)




@pytest.fixture(autouse=True)
def configure_open_meteo_access(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def payload():
    variables = {
        "et0_fao_evapotranspiration": ("mm", [5.2, 4.8]),
        "precipitation_sum": ("mm", [3.0, None]),
        "temperature_2m_max": ("°C", [32.0, 31.0]),
        "temperature_2m_min": ("°C", [21.0, 20.0]),
        "relative_humidity_2m_mean": ("%", [45.0, 50.0]),
        "wind_speed_10m_max": ("m/s", [4.0, 3.0]),
        "shortwave_radiation_sum": ("MJ/m²", [21.0, 19.0]),
    }
    hourly_times = (
        [f"2026-12-10T{hour:02d}:00" for hour in range(15, 24)]
        + [f"2026-12-11T{hour:02d}:00" for hour in range(24)]
    )
    return {
        "latitude": 15.3,
        "longitude": 49.1,
        "timezone": "Asia/Aden",
        "daily_units": {key: value[0] for key, value in variables.items()},
        "daily": {
            "time": ["2026-12-10", "2026-12-11"],
            **{key: value[1] for key, value in variables.items()},
        },
        "hourly_units": {
            "relative_humidity_2m": "%",
            "wind_speed_10m": "m/s",
        },
        "hourly": {
            "time": hourly_times,
            "relative_humidity_2m": [60.0] * 9 + [45.0 + (hour % 5) for hour in range(24)],
            "wind_speed_10m": [3.0] * 9 + [2.0 + (hour % 4) * 0.2 for hour in range(24)],
        },
    }


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, body=None, error=None):
        self.body = body
        self.error = error
        self.calls = 0

    def get(self, url, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return FakeResponse(self.body)


def test_forecast_network_result_preserves_estimated_provenance_and_nulls(tmp_path):
    cache = SQLiteForecastCache(str(tmp_path / "weather.sqlite"))
    result = get_forecast(
        15.3, 49.1, 2, cache=cache,
        session=FakeSession(payload()), now=NOW
    )
    assert result["cache_status"] == "NETWORK"
    assert result["freshness"] == "FRESH"
    assert result["et0_quality"] == "ESTIMATED"
    assert result["operational_recommendation_allowed"] is False
    assert result["api_usage_mode"] == "NON_COMMERCIAL_FREE_API"
    assert result["data_license"] == "CC BY 4.0"
    assert result["records"][0]["et0_fao_evapotranspiration"] == 5.2
    assert result["records"][1]["precipitation_sum"] is None
    assert "precipitation_sum" in result["missing_variables"]
    assert result["raw_precipitation_is_effective_rainfall"] is False
    assert result["records"][0]["climate_input_status"] == "INCOMPLETE_HOURLY_COVERAGE"
    assert result["records"][0]["relative_humidity_2m_min_from_hourly"] is None
    assert result["records"][1]["climate_input_status"] == "COMPLETE_LOCAL_DAY_HOURLY_AGGREGATE"
    assert result["records"][1]["relative_humidity_2m_min_from_hourly"] == 45.0
    assert result["records"][1]["wind_speed_10m_mean_from_hourly"] == pytest.approx(
        sum(2.0 + (hour % 4) * 0.2 for hour in range(24)) / 24
    )


def test_fresh_cache_is_used_without_network(tmp_path):
    cache = SQLiteForecastCache(str(tmp_path / "weather.sqlite"))
    session = FakeSession(payload())
    first = get_forecast(15.3, 49.1, 2, cache=cache, session=session, now=NOW)
    second_session = FakeSession(error=requests.ConnectionError("offline"))
    second = get_forecast(
        15.3, 49.1, 2, cache=cache,
        session=second_session, now=NOW + timedelta(minutes=20)
    )
    assert first["cache_status"] == "NETWORK"
    assert second["cache_status"] == "FRESH_CACHE"
    assert second["freshness"] == "FRESH"
    assert second_session.calls == 0


def test_stale_cache_fallback_is_flagged_and_not_operational(tmp_path):
    cache = SQLiteForecastCache(str(tmp_path / "weather.sqlite"))
    get_forecast(15.3, 49.1, 2, cache=cache, session=FakeSession(payload()), now=NOW)
    result = get_forecast(
        15.3, 49.1, 2, cache=cache,
        session=FakeSession(error=requests.ConnectionError("offline")),
        now=NOW + timedelta(hours=4),
    )
    assert result["cache_status"] == "STALE_CACHE"
    assert result["freshness"] == "STALE"
    assert result["operational_recommendation_allowed"] is False
    assert "stale" in result["stale_warning"].lower()


def test_expired_stale_cache_is_not_returned(tmp_path):
    cache = SQLiteForecastCache(str(tmp_path / "weather.sqlite"))
    get_forecast(15.3, 49.1, 2, cache=cache, session=FakeSession(payload()), now=NOW)
    with pytest.raises(WeatherForecastError):
        get_forecast(
            15.3, 49.1, 2, cache=cache,
            session=FakeSession(error=requests.ConnectionError("offline")),
            now=NOW + timedelta(hours=25),
        )


def test_rejects_wrong_provider_units(tmp_path):
    bad = payload()
    bad["daily_units"]["et0_fao_evapotranspiration"] = "inch"
    with pytest.raises(WeatherForecastError):
        get_forecast(
            15.3, 49.1, 2,
            cache=SQLiteForecastCache(str(tmp_path / "weather.sqlite")),
            session=FakeSession(bad),
            now=NOW,
        )


@pytest.mark.parametrize("latitude,longitude,days", [
    (91, 49, 3), (15, 181, 3), (15, 49, 0), (15, 49, 8),
])
def test_rejects_invalid_forecast_request(latitude, longitude, days, tmp_path):
    with pytest.raises(ValueError):
        get_forecast(
            latitude, longitude, days,
            cache=SQLiteForecastCache(str(tmp_path / "weather.sqlite")),
            session=FakeSession(payload()),
            now=NOW,
        )


def test_hourly_climate_aggregation_rejects_invalid_units(tmp_path):
    body = payload()
    body["hourly_units"]["relative_humidity_2m"] = "fraction"
    with pytest.raises(WeatherForecastError, match="hourly unit"):
        get_forecast(
            15.3, 49.1, 2,
            cache=SQLiteForecastCache(str(tmp_path / "weather.sqlite")),
            session=FakeSession(body),
            now=NOW,
        )


def test_hourly_climate_aggregation_does_not_fill_missing_hourly_values(tmp_path):
    body = payload()
    body["hourly"]["relative_humidity_2m"][-1] = None
    result = get_forecast(
        15.3, 49.1, 2,
        cache=SQLiteForecastCache(str(tmp_path / "weather.sqlite")),
        session=FakeSession(body),
        now=NOW,
    )
    assert result["records"][1]["climate_input_status"] == "INCOMPLETE_HOURLY_COVERAGE"
    assert result["records"][1]["relative_humidity_2m_min_from_hourly"] is None
    assert result["records"][1]["wind_speed_10m_mean_from_hourly"] is None


def test_hourly_climate_aggregation_rejects_duplicate_timestamps(tmp_path):
    body = payload()
    body["hourly"]["time"][1] = body["hourly"]["time"][0]
    with pytest.raises(WeatherForecastError, match="ordered|duplicate"):
        get_forecast(
            15.3, 49.1, 2,
            cache=SQLiteForecastCache(str(tmp_path / "weather.sqlite")),
            session=FakeSession(body),
            now=NOW,
        )


def test_hourly_local_day_aggregation_handles_dst_spring_forward():
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 3, 29, 0, 0, tzinfo=zone).astimezone(timezone.utc)
    end = datetime(2026, 3, 30, 0, 0, tzinfo=zone).astimezone(timezone.utc)
    times = []
    current = start
    while current < end:
        times.append(current.astimezone(zone).isoformat(timespec="minutes"))
        current += timedelta(hours=1)

    result = _aggregate_hourly_climate_inputs(
        {
            "timezone": "Europe/Berlin",
            "hourly_units": {"relative_humidity_2m": "%", "wind_speed_10m": "m/s"},
            "hourly": {
                "time": times,
                "relative_humidity_2m": [40.0] * len(times),
                "wind_speed_10m": [3.0] * len(times),
            },
        },
        ["2026-03-29"],
    )

    assert len(times) == 23
    assert result["2026-03-29"]["climate_input_status"] == "COMPLETE_LOCAL_DAY_HOURLY_AGGREGATE"
    assert result["2026-03-29"]["climate_hourly_expected_count"] == 23
