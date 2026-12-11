
from datetime import date

import pytest
import requests

from climateserv_client import (
    ClimateServClient,
    ClimateServConfig,
    ClimateServError
)

from open_meteo_rainfall import (
    OpenMeteoError,
    fetch_daily_rainfall
)




@pytest.fixture(autouse=True)
def configure_open_meteo_access(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"HTTP {self.status_code}"
            )


class FakeClimateSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, data, **kwargs):
        self.calls.append(("POST", url, data))
        return self.responses.pop(0)

    def get(self, url, params, **kwargs):
        self.calls.append(("GET", url, params))
        return self.responses.pop(0)


class FakeOpenMeteoSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params, **kwargs):
        self.calls.append((url, params))
        return self.response


def make_climateserv_client(responses):
    session = FakeClimateSession(responses)

    config = ClimateServConfig(
        max_wait_seconds=10,
        poll_seconds=0
    )

    clock_values = iter([0, 0, 0, 0, 0, 0])

    client = ClimateServClient(
        config=config,
        session=session,
        sleep=lambda _: None,
        clock=lambda: next(clock_values)
    )

    return client, session


def test_climateserv_parses_daily_chirps_series_and_nodata():
    client, session = make_climateserv_client([
        FakeResponse([
            "7e917e63-600d-4a1e-a069-ab8f73c9fcaf"
        ]),
        FakeResponse([100.0]),
        FakeResponse({
            "data": [
                {
                    "date": "1/11/2025",
                    "epochTime": "1761955200",
                    "value": {"avg": 0.0}
                },
                {
                    "date": "2/11/2025",
                    "epochTime": "1762041600",
                    "value": {"avg": 1.25}
                },
                {
                    "date": "3/11/2025",
                    "epochTime": "1762128000",
                    "value": {"avg": -9999}
                }
            ]
        })
    ])

    result = client.fetch_daily_point(
        49.124,
        14.543,
        date(2025, 11, 1),
        date(2025, 11, 3)
    )

    assert result["provider"] == "ClimateSERV / SERVIR"
    assert result["datatype"] == 0
    assert result["records"][0]["precipitation_mm"] == 0.0
    assert result["records"][1]["precipitation_mm"] == pytest.approx(1.25)
    assert result["records"][2]["precipitation_mm"] is None
    assert len(session.calls) == 3
    assert session.calls[0][0] == "POST"


def test_climateserv_resolves_ambiguous_date_using_epoch_seconds():
    item = {
        "date": "11/1/2025",
        "epochTime": "1761955200",
        "value": {"avg": 1.25}
    }

    result = ClimateServClient._resolve_date(
        item,
        date(2025, 11, 1),
        date(2025, 11, 3)
    )

    assert result == date(2025, 11, 1)


def test_climateserv_resolves_ambiguous_date_using_requested_range():
    item = {
        "date": "1/11/2025",
        "value": {"avg": 1.25}
    }

    result = ClimateServClient._resolve_date(
        item,
        date(2025, 11, 1),
        date(2025, 11, 3)
    )

    assert result == date(2025, 11, 1)


def test_climateserv_supports_epoch_milliseconds():
    item = {
        "date": "1/11/2025",
        "epochTime": "1761955200000",
        "value": {"avg": 1.25}
    }

    result = ClimateServClient._resolve_date(
        item,
        date(2025, 11, 1),
        date(2025, 11, 3)
    )

    assert result == date(2025, 11, 1)


def test_climateserv_rejects_date_epoch_mismatch():
    item = {
        "date": "2/11/2025",
        "epochTime": "1761955200",
        "value": {"avg": 1.25}
    }

    with pytest.raises(
        ClimateServError,
        match="date and epochTime disagree"
    ):
        ClimateServClient._resolve_date(
            item,
            date(2025, 11, 1),
            date(2025, 11, 3)
        )


def test_climateserv_rejects_invalid_epoch():
    item = {
        "date": "1/11/2025",
        "epochTime": "not-a-timestamp",
        "value": {"avg": 1.25}
    }

    with pytest.raises(
        ClimateServError,
        match="Invalid ClimateSERV epochTime"
    ):
        ClimateServClient._resolve_date(
            item,
            date(2025, 11, 1),
            date(2025, 11, 3)
        )


def test_climateserv_rejects_missing_dates():
    client, _ = make_climateserv_client([
        FakeResponse([
            "7e917e63-600d-4a1e-a069-ab8f73c9fcaf"
        ]),
        FakeResponse([100.0]),
        FakeResponse({
            "data": [
                {
                    "date": "1/11/2025",
                    "value": {"avg": 0.0}
                }
            ]
        })
    ])

    with pytest.raises(
        ClimateServError,
        match="omitted requested dates"
    ):
        client.fetch_daily_point(
            49.124,
            14.543,
            date(2025, 11, 1),
            date(2025, 11, 2)
        )


def test_climateserv_rejects_negative_precipitation():
    client, _ = make_climateserv_client([
        FakeResponse([
            "7e917e63-600d-4a1e-a069-ab8f73c9fcaf"
        ]),
        FakeResponse([100.0]),
        FakeResponse({
            "data": [
                {
                    "date": "1/11/2025",
                    "value": {"avg": -1.0}
                }
            ]
        })
    ])

    with pytest.raises(
        ClimateServError,
        match="Negative precipitation"
    ):
        client.fetch_daily_point(
            49.124,
            14.543,
            date(2025, 11, 1),
            date(2025, 11, 1)
        )


def test_climateserv_rejects_invalid_coordinates_before_network_call():
    client, session = make_climateserv_client([])

    with pytest.raises(ValueError, match="WGS84"):
        client.fetch_daily_point(
            220.0,
            14.543,
            date(2025, 11, 1),
            date(2025, 11, 1)
        )

    assert session.calls == []


def test_climateserv_rejects_invalid_job_id():
    client, _ = make_climateserv_client([
        FakeResponse(["not-a-uuid"])
    ])

    with pytest.raises(
        ClimateServError,
        match="Invalid ClimateSERV job ID"
    ):
        client.fetch_daily_point(
            49.124,
            14.543,
            date(2025, 11, 1),
            date(2025, 11, 1)
        )


def test_open_meteo_daily_rainfall_is_labeled_as_independent_source():
    session = FakeOpenMeteoSession(
        FakeResponse({
            "latitude": 14.5,
            "longitude": 49.1,
            "timezone": "GMT",
            "daily_units": {"precipitation_sum": "mm"},
            "daily": {
                "time": [
                    "2025-11-01",
                    "2025-11-02"
                ],
                "precipitation_sum": [
                    0.0,
                    2.4
                ]
            }
        })
    )

    result = fetch_daily_rainfall(
        49.124,
        14.543,
        date(2025, 11, 1),
        date(2025, 11, 2),
        session
    )

    assert result["provider"] == "Open-Meteo"
    assert result["data_license"] == "CC BY 4.0"
    assert "not CHIRPS" in result["provenance_note"]
    assert result["records"][1]["precipitation_mm"] == pytest.approx(2.4)
    assert session.calls[0][1]["timezone"] == "UTC"
    assert session.calls[0][1]["models"] == "era5"


def test_open_meteo_rejects_inconsistent_arrays():
    session = FakeOpenMeteoSession(
        FakeResponse({
            "daily_units": {"precipitation_sum": "mm"},
            "daily": {
                "time": ["2025-11-01"],
                "precipitation_sum": []
            }
        })
    )

    with pytest.raises(
        OpenMeteoError,
        match="inconsistent"
    ):
        fetch_daily_rainfall(
            49.124,
            14.543,
            date(2025, 11, 1),
            date(2025, 11, 1),
            session
        )
