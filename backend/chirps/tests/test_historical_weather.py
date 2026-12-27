from datetime import date, datetime, timedelta, timezone

import pytest
import requests

from historical_weather import (
    HistoricalWeatherError,
    fetch_historical_weather,
)




@pytest.fixture(autouse=True)
def configure_open_meteo_access(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def payload():
    variables = {
        "temperature_2m_mean": ("°C", [25.0, 26.0]),
        "temperature_2m_max": ("°C", [31.0, 32.0]),
        "temperature_2m_min": ("°C", [19.0, 20.0]),
        "precipitation_sum": ("mm", [2.0, None]),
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
        "elevation": 120.0,
        "timezone": "Asia/Aden",
        "daily_units": {key: value[0] for key, value in variables.items()},
        "daily": {
            "time": ["2026-11-30", "2026-12-01"],
            **{key: value[1] for key, value in variables.items()},
        },
    }


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.body = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            response = requests.Response()
            response.status_code = self.status_code
            raise requests.HTTPError(f"HTTP {self.status_code}", response=response)

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, body=None, error=None, sequence=None):
        self.body = body
        self.error = error
        self.sequence = list(sequence or [])
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.sequence:
            item = self.sequence.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if self.error:
            raise self.error
        return FakeResponse(self.body)


def test_fetches_era5_and_preserves_provenance_missing_values_and_et0_cross_check():
    session = FakeSession(payload())
    result = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=session, now=NOW,
    )

    assert result["source_id"] == "open_meteo_era5_seamless_reanalysis"
    assert result["evidence_class"] == "MODEL_ESTIMATE"
    assert result["model_id"] == "era5_seamless"
    assert result["data_license"] == "CC BY 4.0"
    assert result["provider_billing_call_equivalent_estimate"] > 0
    assert result["raw_precipitation_is_effective_rainfall"] is False
    assert result["provider_units"]["et0_fao_evapotranspiration"] == "mm"
    assert result["units"]["et0_fao_evapotranspiration"] == "mm/day"
    assert result["units"]["precipitation_sum"] == "mm/day"
    assert result["records"][0]["et0_fao56_daily_aggregates_mm_day"] is not None
    assert result["records"][0]["et0_comparison_status"] == "DIFFERENCE_REPORTED_NOT_VALIDATION"
    assert result["records"][1]["precipitation_sum"] is None
    assert "precipitation_sum" in result["missing_variables"]
    assert session.calls[0][1]["params"]["models"] == "era5_seamless"
    assert session.calls[0][1]["params"]["wind_speed_unit"] == "ms"


def test_missing_provider_date_is_preserved_as_null_record():
    body = payload()
    body["daily"]["time"] = ["2026-11-30"]
    for key in body["daily"]:
        if key != "time":
            body["daily"][key] = body["daily"][key][:1]
    result = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=FakeSession(body), now=NOW,
    )

    assert result["missing_dates"] == ["2026-12-01"]
    assert result["records"][1]["record_status"] == "MISSING_DATE"
    assert result["records"][1]["et0_fao_evapotranspiration"] is None


def test_wrong_units_are_rejected():
    body = payload()
    body["daily_units"]["wind_speed_10m_mean"] = "km/h"
    with pytest.raises(HistoricalWeatherError, match="unit"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(body), now=NOW,
        )


def test_rejects_reversed_dates_and_long_intervals():
    with pytest.raises(ValueError, match="earlier"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 12, 2), date(2026, 12, 1),
            session=FakeSession(payload()), now=NOW,
        )
    with pytest.raises(ValueError, match="366"):
        fetch_historical_weather(
            15.3, 49.1, date(2025, 1, 1), date(2026, 1, 2),
            session=FakeSession(payload()), now=NOW,
        )


def test_rejects_future_end_date():
    with pytest.raises(ValueError, match="future"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 12, 10), date(2026, 12, 12),
            session=FakeSession(payload()), now=NOW,
        )


def test_rejects_inconsistent_temperature_and_humidity_ranges():
    body = payload()
    body["daily"]["temperature_2m_min"][0] = 40.0
    with pytest.raises(HistoricalWeatherError, match="temperature"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(body), now=NOW,
        )

    body = payload()
    body["daily"]["relative_humidity_2m_min"][0] = 95.0
    with pytest.raises(HistoricalWeatherError, match="humidity"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(body), now=NOW,
        )


def test_transient_connection_failure_retries_then_returns_valid_data(monkeypatch):
    sleeps = []
    monkeypatch.setattr("historical_weather.time.sleep", sleeps.append)
    session = FakeSession(sequence=[
        requests.ConnectionError("temporary network failure"),
        FakeResponse(payload()),
    ])
    result = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=session, now=NOW,
    )
    assert result["records"][0]["precipitation_sum"] == 2.0
    assert len(session.calls) == 2
    assert sleeps == [1.0]


def test_retryable_server_error_retries_but_permanent_client_error_does_not(monkeypatch):
    sleeps = []
    monkeypatch.setattr("historical_weather.time.sleep", sleeps.append)
    retrying = FakeSession(sequence=[
        FakeResponse({}, status_code=503),
        FakeResponse(payload()),
    ])
    result = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=retrying, now=NOW,
    )
    assert result["records"][0]["precipitation_sum"] == 2.0
    assert len(retrying.calls) == 2
    assert sleeps == [1.0]

    permanent = FakeSession(sequence=[FakeResponse({}, status_code=400)])
    with pytest.raises(HistoricalWeatherError):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=permanent, now=NOW,
        )
    assert len(permanent.calls) == 1


def test_repeated_network_failure_is_not_replaced_with_fabricated_data(monkeypatch):
    sleeps = []
    monkeypatch.setattr("historical_weather.time.sleep", sleeps.append)
    session = FakeSession(error=requests.ConnectionError("offline"))
    with pytest.raises(HistoricalWeatherError):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=session, now=NOW,
        )
    assert len(session.calls) == 3
    assert sleeps == [1.0, 2.0]


def test_fresh_exact_request_cache_skips_second_era5_network_call(tmp_path):
    from weather_forecast import SQLiteForecastCache

    cache = SQLiteForecastCache(str(tmp_path / "provider-cache.sqlite"))
    first_session = FakeSession(payload())
    first = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=first_session, cache=cache, now=NOW,
    )
    second_session = FakeSession(error=requests.ConnectionError("offline"))
    second = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=second_session, cache=cache,
        now=NOW + timedelta(hours=1),
    )

    assert first["cache_status"] == "NETWORK"
    assert second["cache_status"] == "FRESH_CACHE"
    assert second["retrieved_at_utc"] == first["retrieved_at_utc"]
    assert second_session.calls == []

def test_explicit_gmt_timezone_aligns_daily_rainfall_with_utc_sources():
    body = payload()
    body["timezone"] = "GMT"
    body["utc_offset_seconds"] = 0
    session = FakeSession(body)
    result = fetch_historical_weather(
        15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
        session=session, now=NOW, timezone_name="GMT",
    )
    assert session.calls[0][1]["params"]["timezone"] == "GMT"
    assert result["timezone"] == "GMT"


def test_explicit_timezone_rejects_provider_returning_a_different_day_boundary():
    with pytest.raises(HistoricalWeatherError, match="unexpected time zone"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(payload()), now=NOW, timezone_name="GMT",
        )


def test_rejects_invalid_explicit_timezone():
    with pytest.raises(ValueError, match="valid IANA"):
        fetch_historical_weather(
            15.3, 49.1, date(2026, 11, 30), date(2026, 12, 1),
            session=FakeSession(payload()), now=NOW, timezone_name="Not/A_Real_Zone",
        )
