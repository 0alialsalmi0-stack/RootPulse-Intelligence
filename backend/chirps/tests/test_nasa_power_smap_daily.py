from datetime import date

import pytest

from nasa_power_smap_daily import (
    NasaPowerSmapError,
    PARAMETERS,
    fetch_nasa_power_smap_daily,
)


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


def make_payload():
    names = {
        "SFMC": "m^3/m^3",
        "RZMC": "m^3/m^3",
        "PRMC": "m^3/m^3",
    }
    return {
        "header": {"parameter": names, "api_version": "v10"},
        "geometry": {"coordinates": [48.2, 15.5]},
        "properties": {
            "parameter": {
                name: {"20261201": 0.22, "20261202": 0.25}
                for name in PARAMETERS
            }
        },
    }


def test_power_smap_daily_returns_separate_rootzone_surface_and_percentile():
    session = Session(make_payload())
    result = fetch_nasa_power_smap_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2), session=session
    )
    assert result["source_id"] == "nasa_power_smap_l4_daily"
    assert result["evidence_class"] == "MODEL_ESTIMATE"
    assert result["records"][0]["RZMC"] == pytest.approx(0.22)
    assert result["records"][0]["SFMC"] == pytest.approx(0.22)
    assert result["root_zone_depth"] == "0-100 cm vertical average"
    assert result["surface_depth"] == "0-5 cm vertical average"
    assert result["credentials_required"] is False
    assert result["do_not_merge_with_direct_nsidc_series"] is True
    assert session.calls[0][1]["community"] == "HY"
    assert session.calls[0][1]["time-standard"] == "UTC"


def test_power_smap_missing_values_remain_null_and_invalid_units_fail():
    payload = make_payload()
    payload["properties"]["parameter"]["RZMC"]["20261201"] = -999
    result = fetch_nasa_power_smap_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
        session=Session(payload),
    )
    assert result["records"][0]["RZMC"] is None
    assert result["records"][0]["record_status"] == "PARTIAL"

    payload = make_payload()
    payload["header"]["parameter"]["RZMC"] = "mm"
    with pytest.raises(NasaPowerSmapError, match="unit is unexpected"):
        fetch_nasa_power_smap_daily(
            15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
            session=Session(payload),
        )


def test_power_smap_rejects_out_of_range_dates_and_values():
    with pytest.raises(NasaPowerSmapError, match="begin on"):
        fetch_nasa_power_smap_daily(
            15.5, 48.2, date(2010, 1, 1), date(2010, 1, 2),
            session=Session(make_payload()),
        )
    payload = make_payload()
    payload["properties"]["parameter"]["RZMC"]["20261201"] = 1.5
    with pytest.raises(NasaPowerSmapError, match="outside 0–1"):
        fetch_nasa_power_smap_daily(
            15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
            session=Session(payload),
        )

def test_power_smap_uses_published_hydrology_units_when_header_omits_them():
    payload = make_payload()
    payload["header"].pop("parameter")
    result = fetch_nasa_power_smap_daily(
        15.5, 48.2, date(2026, 12, 1), date(2026, 12, 2),
        session=Session(payload),
    )
    assert result["units"]["SFMC"] == "m³/m³"
    assert result["units"]["RZMC"] == "m³/m³"
    assert result["units_returned_by_api"] is False
    assert "NASA POWER Hydrology methodology" in result["unit_metadata_source"]
