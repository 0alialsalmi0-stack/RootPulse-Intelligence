from datetime import date
import io

import h5py
import numpy as np
import pytest

from gpm_imerg_client import (
    CMR_GRANULES_URL,
    GpmImergError,
    fetch_gpm_imerg_final_daily,
)


def make_netcdf4():
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as handle:
        # IMERG Final Daily V07 stores its datasets at the file root.
        group = handle
        group.create_dataset("lat", data=np.array([15.45, 15.55], dtype="float32"))
        group.create_dataset("lon", data=np.array([48.15, 48.25, 48.35], dtype="float32"))
        group.create_dataset(
            "precipitation",
            data=np.array([[[0.0, 3.2], [4.1, 5.2], [6.3, 7.4]]], dtype="float32"),
        )
        group.create_dataset(
            "precipitation_cnt",
            data=np.array([[[48, 47], [46, 45], [44, 43]]], dtype="float32"),
        )
        group.create_dataset(
            "randomError",
            data=np.array([[[0.0, 0.3], [0.4, 0.5], [0.6, 0.7]]], dtype="float32"),
        )
    return buffer.getvalue()


class Response:
    def __init__(self, body=None, content=None):
        self.body = body
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.content


class Session:
    def __init__(self, target_date):
        self.target_date = target_date
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == CMR_GRANULES_URL:
            return Response({
                "feed": {"entry": [{
                    "producer_granule_id": f"GPM_3IMERGDF_{self.target_date:%Y%m%d}.nc4",
                    "time_start": f"{self.target_date.isoformat()}T00:00:00.000Z",
                    "links": [{
                        "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                        "href": "https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGDF.07/file.nc4",
                    }],
                }]}
            })
        return Response(content=make_netcdf4())


def test_imerg_daily_final_preserves_rate_count_and_error():
    target = date(2026, 8, 1)
    session = Session(target)
    result = fetch_gpm_imerg_final_daily(
        15.55, 48.35, target,
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["source_id"] == "gpm_imerg_final_daily_v07"
    assert result["version"] == "07"
    assert result["run_type"] == "FINAL"
    assert result["evidence_class"] == "SATELLITE_GAUGE_MERGED_ESTIMATE"
    assert result["evidence"]["precipitation_rate_mm_day"] == pytest.approx(7.4)
    assert result["evidence"]["valid_half_hourly_sample_count"] == 43
    assert result["evidence"]["random_error_mm_day"] == pytest.approx(0.7)
    assert result["raw_precipitation_is_effective_rainfall"] is False
    assert result["operational_recommendation_allowed"] is False
    assert session.calls[1][1]["headers"]["Authorization"] == "Bearer " + "x" * 32


def test_imerg_requires_earthdata_token_and_rejects_recent_final_window():
    session = Session(date(2026, 8, 1))
    with pytest.raises(GpmImergError, match="NASA_EARTHDATA_TOKEN_REQUIRED"):
        fetch_gpm_imerg_final_daily(
            15.5, 48.2, date(2026, 8, 1), session=session
        )
    assert session.calls == []

    from datetime import datetime, timezone, timedelta
    recent = datetime.now(timezone.utc).date() - timedelta(days=10)
    with pytest.raises(GpmImergError, match="CONSERVATIVE_PUBLICATION_WINDOW"):
        fetch_gpm_imerg_final_daily(
            15.5, 48.2, recent, earthdata_token="x" * 32, session=session
        )


def test_imerg_rejects_wrong_granule_date_and_invalid_coordinates():
    target = date(2026, 8, 1)
    session = Session(target)
    with pytest.raises(GpmImergError, match="latitude"):
        fetch_gpm_imerg_final_daily(
            91, 48.2, target, earthdata_token="x" * 32, session=session
        )


def test_imerg_latest_mode_selects_newest_available_granule_in_bounded_window():
    from datetime import datetime, timezone
    target = date(2026, 8, 1)
    session = Session(target)
    result = fetch_gpm_imerg_final_daily(
        15.45, 48.15, None,
        as_of=datetime(2026, 12, 19, tzinfo=timezone.utc).date(),
        lookback_days=730,
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["target_date"] == "2026-08-01"
    assert result["run_type"] == "FINAL"
    assert session.calls[0][1]["params"]["temporal"].startswith("2024-12-19")
