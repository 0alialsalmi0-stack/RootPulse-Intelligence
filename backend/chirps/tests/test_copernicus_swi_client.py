from datetime import date
import io

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from copernicus_swi_client import (
    EVALSCRIPT,
    PROCESS_URL,
    TOKEN_URL,
    CopernicusSwiError,
    fetch_copernicus_swi_daily,
)


def geotiff():
    memory = rasterio.io.MemoryFile()
    with memory.open(
        driver="GTiff",
        width=1,
        height=1,
        count=8,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(48.2, 15.5, 0.009, 0.009),
    ) as dataset:
        values = np.array(
            [40, 42, 44, 46, 48, 50, 52, 54],
            dtype="float32",
        ).reshape(8, 1, 1)
        dataset.write(values)
    content = memory.read()
    memory.close()
    return content


class Response:
    def __init__(self, *, body=None, content=None, status=200):
        self.body = body
        self.content = content
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(response=self)

    def json(self):
        return self.body


class Session:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == TOKEN_URL:
            return Response(body={"access_token": "access-token-test", "expires_in": 3600})
        if url == PROCESS_URL:
            return Response(content=geotiff())
        raise AssertionError("Unexpected URL")


def test_copernicus_swi_returns_scaled_indices_and_marks_unavailable_quality_fields():
    session = Session()
    result = fetch_copernicus_swi_daily(
        15.5, 48.2, date(2026, 12, 17),
        client_id="swi-test-client-001",
        client_secret="swi-test-secret",
        session=session,
    )
    assert result["source_id"] == "copernicus_clms_swi_global_1km_daily_v3"
    assert result["soil_water_index_percent_by_t_days"]["2"] == pytest.approx(40)
    assert result["soil_water_index_percent_by_t_days"]["100"] == pytest.approx(54)
    assert result["quality_flag_percent_by_t_days_raw"]["2"] is None
    assert result["surface_state_flag"] is None
    assert result["quality_flags_available"] is False
    assert result["surface_state_flag_available"] is False
    assert "not configured in this collection" in result["quality_fields_availability_note"]
    assert result["is_volumetric_soil_moisture"] is False
    assert result["t_values_are_temporal_response_days_not_physical_depths"] is True
    assert len(session.calls) == 2
    process_call = next(call for call in session.calls if call[0] == PROCESS_URL)
    assert process_call[1]["headers"]["Authorization"] == "Bearer access-token-test"
    assert process_call[1]["json"]["input"]["data"][0]["type"].startswith("byoc-")
    evalscript = process_call[1]["json"]["evalscript"]
    for band in (
        "SWI002", "SWI005", "SWI010", "SWI015",
        "SWI020", "SWI040", "SWI060", "SWI100",
    ):
        assert band in evalscript
    assert "QFLAG" not in evalscript
    assert "SSF" not in evalscript
    assert "function evaluatePixel(sample)" in evalscript
    assert "const s = sample || {};" in evalscript
    assert "samples[0]" not in evalscript


def test_copernicus_swi_token_is_reused_and_missing_bands_are_null():
    session = Session()
    client_id = "swi-token-cache-test-002"
    fetch_copernicus_swi_daily(
        15.5, 48.2, date(2026, 12, 17),
        client_id=client_id, client_secret="secret", session=session,
    )
    fetch_copernicus_swi_daily(
        15.5, 48.2, date(2026, 12, 17),
        client_id=client_id, client_secret="secret", session=session,
    )
    assert sum(url == TOKEN_URL for url, _ in session.calls) == 1
    assert sum(url == PROCESS_URL for url, _ in session.calls) == 2


def test_copernicus_swi_requires_credentials_and_validates_target_date():
    with pytest.raises(CopernicusSwiError, match="OAUTH_CREDENTIALS_REQUIRED"):
        fetch_copernicus_swi_daily(15.5, 48.2, date(2026, 12, 17), session=Session())
    with pytest.raises(CopernicusSwiError, match="cannot be in the future"):
        from datetime import datetime, timedelta, timezone
        fetch_copernicus_swi_daily(
            15.5, 48.2, datetime.now(timezone.utc).date() + timedelta(days=1),
            client_id="x", client_secret="y", session=Session(),
        )
