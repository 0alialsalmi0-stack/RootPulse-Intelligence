from datetime import date, datetime, timezone

import pytest
import requests

from historical_forecast import (
    HistoricalForecastError,
    HISTORICAL_FORECAST_START,
    fetch_historical_forecast,
)


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def configure_open_meteo_access(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")


def payload():
    variables = {
        "temperature_2m_mean": ("°C", [25.0, 26.0]),
        "temperature_2m_max": ("°C", [31.0, 32.0]),
        "temperature_2m_min": ("°C", [19.0, 20.0]),
        "precipitation_sum": ("mm", [2.0, 1.0]),
        "et0_fao_evapotranspiration": ("mm", [4.5, 4.8]),
        "relative_humidity_2m_mean": ("%", [55.0, 50.0]),
        "relative_humidity_2m_max": ("%", [85.0, 80.0]),
        "relative_humidity_2m_min": ("%", [35.0, 30.0]),
        "wind_speed_10m_mean": ("m/s", [3.0, 3.2]),
        "wind_speed_10m_max": ("m/s", [6.0, 6.2]),
        "shortwave_radiation_sum": ("MJ/m²", [22.0, 23.0]),
    }
    return {
        "latitude": 15.25,
        "longitude": 49.0,
        "timezone": "Asia/Aden",
        "daily_units": {key: value[0] for key, value in variables.items()},
        "daily": {
            "time": ["2026-11-30", "2026-12-01"],
            **{key: value[1] for key, value in variables.items()},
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
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.body)


def test_fetch_pins_ecmwf_ifs_and_preserves_archive_provenance():
    session = FakeSession(payload())
    result = fetch_historical_forecast(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=session, now=NOW,
    )

    assert result["source_id"] == "open_meteo_ecmwf_ifs_historical_forecast"
    assert result["model_id"] == "ecmwf_ifs"
    assert result["evidence_class"] == "MODEL_ESTIMATE"
    assert result["data_kind"] == "ARCHIVED_OPERATIONAL_FORECAST_MODEL_OUTPUT"
    assert result["spatial_resolution_degrees"] == 0.4
    assert result["units"]["et0_fao_evapotranspiration"] == "mm/day"
    assert result["raw_precipitation_is_effective_rainfall"] is False
    assert result["operational_recommendation_allowed"] is False
    assert session.calls[0][1]["params"]["models"] == "ecmwf_ifs"
    assert session.calls[0][1]["params"]["daily"]


def test_rejects_dates_before_ecmwf_ifs_archive():
    with pytest.raises(ValueError, match="starts on"):
        fetch_historical_forecast(
            15.3, 49.1, date(2022, 11, 6), date(2022, 11, 7),
            session=FakeSession(payload()), now=NOW,
        )


def test_rejects_future_dates_and_intervals_over_31_days():
    with pytest.raises(ValueError, match="future"):
        fetch_historical_forecast(
            15.3, 49.1, date(2026, 12, 10), date(2026, 12, 12),
            session=FakeSession(payload()), now=NOW,
        )
    with pytest.raises(ValueError, match="31"):
        fetch_historical_forecast(
            15.3, 49.1, date(2026, 10, 1), date(2026, 11, 1),
            session=FakeSession(payload()), now=NOW,
        )


def test_wrong_units_and_duplicate_dates_are_rejected():
    body = payload()
    body["daily_units"]["precipitation_sum"] = "inch"
    with pytest.raises(HistoricalForecastError, match="unit"):
        fetch_historical_forecast(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(body), now=NOW,
        )

    body = payload()
    body["daily"]["time"] = ["2026-11-30", "2026-11-30"]
    with pytest.raises(HistoricalForecastError, match="duplicate"):
        fetch_historical_forecast(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(body), now=NOW,
        )


def test_network_failure_does_not_fabricate_archive_values():
    with pytest.raises(HistoricalForecastError):
        fetch_historical_forecast(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(error=requests.ConnectionError("offline")),
            now=NOW,
        )


def test_fresh_exact_request_cache_skips_second_ifs_network_call(tmp_path):
    from datetime import timedelta
    from weather_forecast import SQLiteForecastCache

    cache = SQLiteForecastCache(str(tmp_path / "provider-cache.sqlite"))
    first_session = FakeSession(payload())
    first = fetch_historical_forecast(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=first_session, cache=cache, now=NOW,
    )
    second_session = FakeSession(error=requests.ConnectionError("offline"))
    second = fetch_historical_forecast(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=second_session, cache=cache,
        now=NOW + timedelta(hours=1),
    )

    assert first["cache_status"] == "NETWORK"
    assert second["cache_status"] == "FRESH_CACHE"
    assert second["retrieved_at_utc"] == first["retrieved_at_utc"]
    assert second_session.calls == []
