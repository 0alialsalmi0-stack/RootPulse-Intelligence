from datetime import datetime, timezone
import io

import h5py
import numpy as np
import pytest

from gpm_imerg_half_hourly import (
    CMR_GRANULES_URL,
    GpmImergHalfHourlyError,
    extract_half_hourly,
    fetch_gpm_imerg_final_half_hourly,
    fetch_gpm_imerg_half_hourly_run,
)


def sample_hdf5():
    stream = io.BytesIO()
    with h5py.File(stream, "w") as f:
        g = f.create_group("Grid")
        g.create_dataset("lat", data=np.array([14.95, 15.05], dtype="float32"))
        g.create_dataset("lon", data=np.array([49.85, 49.95], dtype="float32"))
        for name, values, units in (
            ("precipitation", np.array([[[1.2, 3.0], [4.0, 2.0]]], dtype="float32"), "mm/hr"),
            ("randomError", np.array([[[0.2, 0.4], [0.5, 0.3]]], dtype="float32"), "mm/hr"),
            ("precipitationQualityIndex", np.array([[[0.5, 0.7], [0.8, 0.6]]], dtype="float32"), None),
        ):
            ds = g.create_dataset(name, data=values)
            ds.attrs["DimensionNames"] = "time,lon,lat"
            ds.attrs["_FillValue"] = -9999.9
            if units:
                ds.attrs["units"] = units
        bounds = g.create_dataset("time_bnds", data=np.array([[1443310200, 1443312000]], dtype="int32"))
        bounds.attrs["units"] = "seconds since 1980-01-06 00:00:00 UTC"
    return stream.getvalue()


def test_half_hourly_extraction_uses_dimension_names_and_converts_rate_to_interval_total():
    result = extract_half_hourly(sample_hdf5(), 15.05, 49.95)
    assert result["precipitation_rate_mm_hr"] == pytest.approx(2.0)
    assert result["precipitation_accumulation_mm_30min"] == pytest.approx(1.0)
    assert result["random_error_rate_mm_hr"] == pytest.approx(0.3)
    assert result["random_error_accumulation_mm_30min"] == pytest.approx(0.15)
    assert result["precipitation_quality_index_raw"] == pytest.approx(0.6)
    assert result["temporal_resolution_seconds"] == 1800


def test_half_hourly_rejects_missing_or_incompatible_rate_units():
    buffer = io.BytesIO(sample_hdf5())
    with h5py.File(buffer, "r+") as handle:
        del handle["Grid/precipitation"].attrs["units"]
    with pytest.raises(GpmImergHalfHourlyError, match="must declare precipitation-rate units"):
        extract_half_hourly(buffer.getvalue(), 15.05, 49.95)


def test_half_hourly_rejects_invalid_time_bounds_and_missing_fields():
    bad_buffer = io.BytesIO(sample_hdf5())
    with h5py.File(bad_buffer, "r+") as f:
        f["Grid/time_bnds"][0, 1] = f["Grid/time_bnds"][0, 1] + 60
    bad = bad_buffer.getvalue()
    with pytest.raises(GpmImergHalfHourlyError, match="exactly 30 minutes"):
        extract_half_hourly(bad, 15.05, 49.95)

    missing_buffer = io.BytesIO(sample_hdf5())
    with h5py.File(missing_buffer, "r+") as f:
        del f["Grid/precipitationQualityIndex"]
    with pytest.raises(GpmImergHalfHourlyError, match="precipitationQualityIndex"):
        extract_half_hourly(missing_buffer.getvalue(), 15.05, 49.95)


class Response:
    def __init__(self, body=None, content=None, status=200):
        self.body, self.content, self.status_code = body, content, status
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            error = requests.HTTPError(response=self)
            raise error

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.content


class Session:
    def __init__(
        self,
        granule_id="3B-HHR.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.HDF5",
        data_url="https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGHH.07/sample.HDF5",
    ):
        self.calls = []
        self.granule_id = granule_id
        self.data_url = data_url

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == CMR_GRANULES_URL:
            return Response(body={"feed": {"entry": [{
                "producer_granule_id": self.granule_id,
                "time_start": "2025-09-30T23:30:00.000Z",
                "links": [{
                    "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                    "href": self.data_url,
                }],
            }]}})
        return Response(content=sample_hdf5())


def test_fetch_uses_current_earthdata_cloud_host_and_exact_utc_interval():
    session = Session()
    result = fetch_gpm_imerg_final_half_hourly(
        15.05, 49.95,
        datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["source_id"] == "gpm_imerg_final_half_hourly_v07"
    assert result["run_type"] == "FINAL"
    assert result["version"] == "07B"
    assert result["evidence"]["time_start_utc"] == "2025-09-30T23:30:00Z"
    assert session.calls[1][1]["headers"]["Authorization"] == "Bearer " + "x" * 32


def test_fetch_requires_token_and_half_hour_boundary():
    session = Session()
    with pytest.raises(GpmImergHalfHourlyError, match="NASA_EARTHDATA_TOKEN_REQUIRED"):
        fetch_gpm_imerg_final_half_hourly(
            15, 49, datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc), session=session
        )
    with pytest.raises(GpmImergHalfHourlyError, match="half-hour boundary"):
        fetch_gpm_imerg_final_half_hourly(
            15, 49, datetime(2025, 9, 30, 23, 20, tzinfo=timezone.utc),
            earthdata_token="x" * 32, session=session
        )


@pytest.mark.parametrize(
    ("run_type", "short_name", "granule_id", "source_id"),
    [
        ("EARLY", "GPM_3IMERGHHE", "3B-HHR-E.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.HDF5", "gpm_imerg_early_half_hourly_v07"),
        ("LATE", "GPM_3IMERGHHL", "3B-HHR-L.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.HDF5", "gpm_imerg_late_half_hourly_v07"),
        ("FINAL", "GPM_3IMERGHH", "3B-HHR.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.HDF5", "gpm_imerg_final_half_hourly_v07"),
    ],
)
def test_fetch_supports_distinct_early_late_final_catalogues(run_type, short_name, granule_id, source_id):
    session = Session(granule_id=granule_id)
    result = fetch_gpm_imerg_half_hourly_run(
        15.05, 49.95,
        datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
        run_type=run_type,
        max_lag_hours=0,
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["source_id"] == source_id
    assert result["run_type"] == run_type
    assert session.calls[0][1]["params"]["short_name"] == short_name


def test_generic_half_hourly_fetch_rejects_unknown_run_type():
    with pytest.raises(GpmImergHalfHourlyError, match="EARLY, LATE or FINAL"):
        fetch_gpm_imerg_half_hourly_run(
            15, 49, datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
            run_type="PROVISIONAL", earthdata_token="x" * 32, session=Session(),
        )


def test_early_run_accepts_nasa_rt_h5_granule_suffix():
    session = Session(
        granule_id="3B-HHR-E.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.RT-H5",
        data_url="https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGHHE.07/sample.V07B.RT-H5",
    )
    result = fetch_gpm_imerg_half_hourly_run(
        15.05, 49.95,
        datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
        run_type="EARLY",
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["run_type"] == "EARLY"
    assert result["source_id"] == "gpm_imerg_early_half_hourly_v07"


def test_early_late_lookup_can_search_a_bounded_recent_window():
    session = Session(
        granule_id="3B-HHR-E.MS.MRG.3IMERG.20250930-S233000-E235959.1410.V07B.RT-H5",
        data_url="https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGHHE.07/sample.V07B.RT-H5",
    )
    requested = datetime(2025, 10, 1, 1, 30, tzinfo=timezone.utc)
    result = fetch_gpm_imerg_half_hourly_run(
        15.05, 49.95, requested,
        run_type="EARLY",
        max_lag_hours=2,
        earthdata_token="x" * 32,
        session=session,
    )
    assert session.calls[0][1]["params"]["temporal"].startswith("2025-09-30T23:30:00Z,")
    assert result["staleness_seconds"] == 7200
    assert result["max_lag_hours"] == 2.0
