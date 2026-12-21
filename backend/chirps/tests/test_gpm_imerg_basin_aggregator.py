from __future__ import annotations

from datetime import datetime, timezone
import io

import requests

import h5py
import numpy as np
import pytest

from gpm_imerg_basin_aggregator import (
    GpmImergBasinAggregationError,
    aggregate_imerg_basin_half_hourly,
    fetch_gpm_imerg_basin_half_hourly,
)
from gpm_imerg_half_hourly import CMR_GRANULES_URL


BASIN = {
    "type": "Polygon",
    "coordinates": [[
        [49.0, 14.7], [49.2, 14.7], [49.2, 14.9],
        [49.0, 14.9], [49.0, 14.7],
    ]],
}


def make_granule(missing_one=False):
    content = io.BytesIO()
    start = datetime(2026, 9, 1, tzinfo=timezone.utc)
    epoch = datetime(1980, 1, 6, tzinfo=timezone.utc)
    seconds = (start - epoch).total_seconds()
    with h5py.File(content, "w") as handle:
        grid = handle.create_group("Grid")
        grid.create_dataset("lat", data=np.array([14.65, 14.75, 14.85, 14.95]))
        grid.create_dataset("lon", data=np.array([49.05, 49.15, 49.25, 49.35]))
        precipitation = np.zeros((1, 4, 4), dtype="float32")
        for lon_index in range(4):
            for lat_index in range(4):
                precipitation[0, lon_index, lat_index] = lon_index + lat_index + 1
        if missing_one:
            precipitation[0, 0, 1] = -9999
        precip_ds = grid.create_dataset("precipitation", data=precipitation)
        error_ds = grid.create_dataset("randomError", data=np.full((1, 4, 4), 0.5, dtype="float32"))
        quality_ds = grid.create_dataset("precipitationQualityIndex", data=np.ones((1, 4, 4), dtype="float32"))
        for dataset in (precip_ds, error_ds, quality_ds):
            dataset.attrs["DimensionNames"] = "time,lon,lat"
        precip_ds.attrs["units"] = "mm/hr"
        precip_ds.attrs["_FillValue"] = -9999.0
        error_ds.attrs["units"] = "mm/hr"
        time_bounds = grid.create_dataset("time_bnds", data=np.array([seconds, seconds + 1800]))
        time_bounds.attrs["units"] = "seconds since 1980-01-06 00:00:00 UTC"
    return content.getvalue()


def test_basin_aggregation_is_area_weighted_and_returns_half_hour_amount():
    result = aggregate_imerg_basin_half_hourly(
        make_granule(), BASIN, catchment_id="WADI_01"
    )
    assert result["status"] == "AVAILABLE"
    assert result["spatial_support"] == "CATCHMENT_AREAL_MEAN"
    assert result["catchment_id"] == "WADI_01"
    assert result["valid_area_fraction"] == pytest.approx(1.0)
    assert result["valid_cell_count"] == 4
    assert result["precipitation_rate_mm_h"] == pytest.approx(3.0, abs=0.001)
    assert result["precipitation_mm_30min"] == pytest.approx(1.5, abs=0.001)
    assert result["interval_start_utc"].startswith("2026-09-01T00:00:00")
    assert result["interval_end_utc"].startswith("2026-09-01T00:30:00")


def test_missing_grid_cell_reduces_valid_area_coverage_and_is_not_zero_filled():
    result = aggregate_imerg_basin_half_hourly(
        make_granule(missing_one=True), BASIN, catchment_id="WADI_01"
    )
    assert result["status"] == "PARTIAL_AREAL_COVERAGE"
    assert result["valid_cell_count"] == 3
    assert result["missing_cell_count"] == 1
    assert result["valid_area_fraction"] == pytest.approx(0.75, abs=0.0001)


def test_rejects_point_geometry_and_invalid_catchment_id():
    with pytest.raises(GpmImergBasinAggregationError, match="Polygon"):
        aggregate_imerg_basin_half_hourly(
            make_granule(),
            {"type": "Point", "coordinates": [49.1, 14.8]},
            catchment_id="WADI_01",
        )
    with pytest.raises(GpmImergBasinAggregationError, match="catchment_id"):
        aggregate_imerg_basin_half_hourly(make_granule(), BASIN, catchment_id=" ")



class FakeResponse:
    def __init__(self, body=None, content=None, status=200):
        self.body = body
        self.content = content
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.content


class FakeSession:
    def __init__(self, content, download_status=200):
        self.content = content
        self.download_status = download_status
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == CMR_GRANULES_URL:
            return FakeResponse(body={"feed": {"entry": [{
                "producer_granule_id": "3B-HHR.MS.MRG.3IMERG.20260901-S000000-E002959.0000.V07B.HDF5",
                "time_start": "2026-09-01T00:00:00.000Z",
                "links": [{
                    "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                    "href": "https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGHH.07/sample.HDF5",
                }],
            }]}})
        return FakeResponse(content=self.content, status=self.download_status)


def test_fetch_basin_uses_exact_final_granule_and_preserves_area_support():
    session = FakeSession(make_granule())
    result = fetch_gpm_imerg_basin_half_hourly(
        BASIN,
        catchment_id="WADI_01",
        target_start=datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc),
        run_type="FINAL",
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["source_id"] == "gpm_imerg_final_half_hourly_v07"
    assert result["product_id"] == "GPM_3IMERGHH"
    assert result["run_type"] == "FINAL"
    assert result["spatial_support"] == "CATCHMENT_AREAL_MEAN"
    assert result["evidence"]["valid_area_fraction"] == pytest.approx(1.0)
    assert session.calls[0][1]["params"]["bounding_box"] == "49.0,14.7,49.2,14.9"
    assert session.calls[0][1]["params"]["page_size"] == 20
    assert session.calls[1][1]["headers"]["Authorization"] == "Bearer " + "x" * 32


def test_fetch_basin_reports_upstream_http_status_for_download_failures():
    session = FakeSession(make_granule(), download_status=404)
    with pytest.raises(
        GpmImergBasinAggregationError,
        match=r"granule download failed \(HTTPError, HTTP 404\)",
    ):
        fetch_gpm_imerg_basin_half_hourly(
            BASIN,
            catchment_id="WADI_01",
            target_start=datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc),
            run_type="FINAL",
            earthdata_token="x" * 32,
            session=session,
        )


def test_fetch_basin_rejects_granule_from_wrong_processing_run():
    session = FakeSession(make_granule())
    with pytest.raises(GpmImergBasinAggregationError, match="inconsistent with the requested run"):
        fetch_gpm_imerg_basin_half_hourly(
            BASIN,
            catchment_id="WADI_01",
            target_start=datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc),
            run_type="LATE",
            earthdata_token="x" * 32,
            session=session,
        )
