from datetime import date

import pytest

from nasa_power_daily import NasaPowerError, PARAMETERS, fetch_nasa_power_daily


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class Session:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, *, params, timeout, headers):
        self.calls.append((url, params, timeout, headers))
        return Response(self.payload)


def payload(start="20261201", end="20261202"):
    days = [start, end]
    return {
        "header": {
            "api_version": "v2",
            "parameter": {
                "PRECTOTCORR": "mm/day",
                "T2M": "C",
                "T2M_MAX": "C",
                "T2M_MIN": "C",
                "RH2M": "%",
                "WS10M": "m/s",
                "ALLSKY_SFC_SW_DWN": "kW-hr/m^2/day",
            },
        },
        "geometry": {"coordinates": [48.2, 15.5]},
        "properties": {
            "parameter": {
                name: {day: 1.0 for day in days}
                for name in PARAMETERS
            }
        },
    }


def test_fetch_preserves_nasa_power_identity_native_units_and_utc():
    session = Session(payload())
    result = fetch_nasa_power_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2), session=session
    )

    assert result["source_id"] == "nasa_power_daily"
    assert result["provider"] == "NASA POWER"
    assert result["evidence_class"] == "MODEL_ESTIMATE"
    assert result["data_kind"] == "NASA_POWER_GRIDDED_METEOROLOGY_NOT_FIELD_OBSERVATION"
    assert result["time_standard"] == "UTC"
    assert result["records"][0]["PRECTOTCORR"] == 1.0
    assert result["units"]["ALLSKY_SFC_SW_DWN"] == "kW-hr/m^2/day"
    assert result["et0_provided"] is False
    assert result["raw_precipitation_is_effective_rainfall"] is False
    assert session.calls[0][1]["time-standard"] == "UTC"
    assert session.calls[0][1]["community"] == "AG"


def test_missing_sentinel_is_null_not_zero():
    data = payload()
    data["properties"]["parameter"]["PRECTOTCORR"]["20261201"] = -999.0
    result = fetch_nasa_power_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
        session=Session(data),
    )

    assert result["records"][0]["PRECTOTCORR"] is None
    assert result["records"][0]["record_status"] == "PARTIAL"


def test_missing_date_and_out_of_range_values_are_rejected():
    data = payload()
    del data["properties"]["parameter"]["T2M"]["20261201"]
    with pytest.raises(NasaPowerError, match="omitted T2M"):
        fetch_nasa_power_daily(
            15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
            session=Session(data),
        )

    data = payload()
    data["properties"]["parameter"]["RH2M"]["20261201"] = 140
    with pytest.raises(NasaPowerError, match="physical screening"):
        fetch_nasa_power_daily(
            15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
            session=Session(data),
        )


def test_request_window_is_bounded_and_coordinates_validated():
    with pytest.raises(NasaPowerError, match="cannot exceed"):
        fetch_nasa_power_daily(
            15.5, 48.2, date(2025, 1, 1), date(2026, 1, 2),
            session=Session(payload()),
        )
    with pytest.raises(NasaPowerError, match="latitude"):
        fetch_nasa_power_daily(
            91, 48.2, date(2026, 12, 1), date(2026, 12, 2),
            session=Session(payload()),
        )

def test_power_weather_uses_published_units_when_response_header_omits_them():
    data = payload()
    data["header"].pop("parameter")
    result = fetch_nasa_power_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
        session=Session(data),
    )
    assert result["units"]["PRECTOTCORR"] == "mm/day"
    assert result["units"]["T2M"] == "C"
    assert result["units_returned_by_api"] is False
