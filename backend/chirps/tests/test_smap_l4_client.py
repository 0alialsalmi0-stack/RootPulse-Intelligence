from datetime import datetime, timezone
import io

import h5py
import numpy as np
import pytest

from smap_l4_client import (
    CMR_GRANULES_URL,
    HARMONY_COVERAGE_URL,
    SmapL4Error,
    fetch_smap_l4_harmony_subset,
    fetch_smap_l4_soil_moisture,
    _extract_hdf5,
)


def make_hdf5():
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as handle:
        lat = np.array([[15.45, 15.50], [15.55, 15.60]], dtype="float32")
        lon = np.array([[48.15, 48.20], [48.25, 48.30]], dtype="float32")
        handle.create_dataset("cell_lat", data=lat)
        handle.create_dataset("cell_lon", data=lon)
        group = handle.create_group("Geophysical_Data")
        root = group.create_dataset(
            "sm_rootzone", data=np.array([[0.21, 0.24], [0.26, 0.28]], dtype="float32")
        )
        root.attrs["units"] = "m3 m-3"
        root.attrs["_FillValue"] = -9999.0
        surface = group.create_dataset(
            "sm_surface", data=np.array([[0.18, 0.20], [0.22, 0.23]], dtype="float32")
        )
        surface.attrs["units"] = "m3 m-3"
        surface.attrs["_FillValue"] = -9999.0
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, body=None, content=None, status=200, headers=None):
        self.body = body
        self.content = content
        self.status_code = status
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(response=self)

    def json(self):
        return self.body

    def iter_content(self, chunk_size):
        yield self.content


class FakeSession:
    def __init__(self, entries=None, file_content=None):
        self.entries = entries or []
        self.file_content = file_content or make_hdf5()
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url == CMR_GRANULES_URL:
            return FakeResponse({
                "feed": {"entry": self.entries}
            })
        return FakeResponse(content=self.file_content)


def granule():
    return {
        "dataset_id": "SMAP L4 Global 3-hourly 9 km EASE-Grid Surface and Root Zone Soil Moisture Geophysical Data",
        "producer_granule_id": "SMAP_L4_SM_gph_20261218T000000_Vv8010_001.h5",
        "time_start": "2026-12-18T00:00:00.000Z",
        "links": [{
            "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
            "href": "https://n5eil01u.ecs.nsidc.org/SMAP/file.h5",
        }],
    }


def test_smap_l4_returns_volumetric_root_and_surface_soil_moisture():
    session = FakeSession(entries=[granule()])
    result = fetch_smap_l4_soil_moisture(
        15.50, 48.20,
        as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
        earthdata_token="x" * 32,
        session=session,
    )

    assert result["source_id"] == "nasa_smap_l4_smgp_v8"
    assert result["dataset_short_name"] == "SPL4SMGP"
    assert result["dataset_version"] == "8"
    assert result["evidence_class"] == "MODEL_ESTIMATE"
    assert result["evidence"]["root_zone_soil_moisture_m3_m3"] == pytest.approx(0.24)
    assert result["evidence"]["surface_soil_moisture_m3_m3"] == pytest.approx(0.20)
    assert result["polygon_evidence"] is None
    assert result["evidence"]["root_zone_depth"] == "0-100 cm vertical average"
    assert result["nominal_spatial_resolution_m"] == 9000
    assert result["operational_recommendation_allowed"] is False
    assert session.calls[0][1]["params"]["version"] == "008"
    assert session.calls[1][1]["headers"]["Authorization"] == "Bearer " + "x" * 32


def test_smap_requires_user_supplied_earthdata_token_without_network_call():
    session = FakeSession(entries=[granule()])
    with pytest.raises(SmapL4Error, match="NASA_EARTHDATA_TOKEN_REQUIRED"):
        fetch_smap_l4_soil_moisture(
            15.5, 48.2,
            as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
            session=session,
        )
    assert session.calls == []


def test_smap_rejects_missing_granules_and_untrusted_hosts():
    with pytest.raises(SmapL4Error, match="No accessible"):
        fetch_smap_l4_soil_moisture(
            15.5, 48.2,
            as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
            earthdata_token="x" * 32,
            session=FakeSession(entries=[]),
        )

    bad = granule()
    bad["links"][0]["href"] = "https://example.com/evil.h5"
    with pytest.raises(SmapL4Error, match="No accessible"):
        fetch_smap_l4_soil_moisture(
            15.5, 48.2,
            as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
            earthdata_token="x" * 32,
            session=FakeSession(entries=[bad]),
        )


def test_smap_rejects_invalid_coordinates_and_time():
    with pytest.raises(SmapL4Error, match="latitude"):
        fetch_smap_l4_soil_moisture(
            90, 48, earthdata_token="x" * 32, session=FakeSession()
        )
    with pytest.raises(SmapL4Error, match="timezone-aware"):
        fetch_smap_l4_soil_moisture(
            15.5, 48.2,
            as_of=datetime(2026, 12, 18),
            earthdata_token="x" * 32,
            session=FakeSession(),
        )


class HarmonySession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def test_smap_harmony_subset_reads_only_farm_neighbourhood_and_preserves_depths():
    granule_entry = {
        "producer_granule_id": "SMAP_L4_SM_gph_20261218T000000_Vv8010_001.h5",
        "time_start": "2026-12-18T00:00:00.000Z",
    }
    session = HarmonySession([
        FakeResponse(body={"feed": {"entry": [granule_entry]}}),
        FakeResponse(
            content=make_hdf5(),
            headers={"Content-Type": "application/netcdf"},
        ),
    ])
    result = fetch_smap_l4_harmony_subset(
        15.50, 48.20,
        as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
        earthdata_token="x" * 32,
        session=session,
    )
    assert result["source_id"] == "nasa_smap_l4_smgp_v8_harmony_subset"
    assert result["access_method"].startswith("NASA Harmony spatial and variable subset")
    assert result["evidence"]["root_zone_soil_moisture_m3_m3"] == pytest.approx(0.24)
    assert result["evidence"]["surface_soil_moisture_m3_m3"] == pytest.approx(0.20)
    assert len(session.calls) == 2
    harmony_url, kwargs = session.calls[1]
    assert harmony_url == HARMONY_COVERAGE_URL
    assert kwargs["params"]["granuleName"] == granule_entry["producer_granule_id"]
    assert kwargs["params"]["format"] == "application/netcdf"
    assert len(kwargs["params"]["subset"]) == 2
    assert kwargs["params"]["variable"] == (
        "V3707348437-NSIDC_CPRD,V3707348718-NSIDC_CPRD"
    )
    assert session.calls[0][1]["params"]["version"] == "008"
    assert session.calls[0][1]["params"]["bounding_box"] == "48.15000,15.45000,48.25000,15.55000"
    assert kwargs["headers"]["Authorization"] == "Bearer " + "x" * 32


def test_smap_harmony_polygon_request_returns_explicit_partial_polygon_evidence():
    geometry = {
        "type": "Polygon",
        "coordinates": [[[48.14, 15.44], [48.31, 15.44], [48.31, 15.61],
                         [48.14, 15.61], [48.14, 15.44]]],
    }
    granule_entry = {
        "producer_granule_id": "SMAP_L4_SM_gph_20261218T000000_Vv8010_001.h5",
        "time_start": "2026-12-18T00:00:00.000Z",
    }
    session = HarmonySession([
        FakeResponse(body={"feed": {"entry": [granule_entry]}}),
        FakeResponse(content=make_hdf5(), headers={"Content-Type": "application/netcdf"}),
    ])
    result = fetch_smap_l4_harmony_subset(
        15.50, 48.20,
        as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
        earthdata_token="x" * 32,
        session=session,
        geometry=geometry,
    )
    query = session.calls[1][1]["params"]
    assert query["subset"] == ["lat(15.39000:15.66000)", "lon(48.09000:48.36000)"]
    polygon = result["polygon_evidence"]
    assert polygon["spatial_method"] == "CELL_CENTRE_IN_POLYGON_UNWEIGHTED"
    assert polygon["spatial_support_status"] == "PARTIAL_SPATIAL_SUPPORT"
    assert polygon["root_zone_mean_m3_m3"] == pytest.approx(0.2475)
    assert polygon["operational_recommendation_allowed"] is False


def test_smap_harmony_subset_resolves_async_job_and_signed_result():
    granule_entry = {
        "producer_granule_id": "SMAP_L4_SM_gph_20261218T000000_Vv8010_001.h5",
        "time_start": "2026-12-18T00:00:00.000Z",
    }
    session = HarmonySession([
        FakeResponse(body={"feed": {"entry": [granule_entry]}}),
        FakeResponse(
            body={"jobID": "job-1", "status": "accepted"},
            status=202,
            headers={"Location": "/jobs/job-1"},
        ),
        FakeResponse(
            body={
                "jobID": "job-1",
                "status": "successful",
                "links": [{
                    "rel": "data",
                    "href": "https://harmony.earthdata.nasa.gov/results/subset.nc4",
                }],
            },
            headers={"Content-Type": "application/json"},
        ),
        FakeResponse(
            content=make_hdf5(),
            headers={"Content-Type": "application/netcdf"},
        ),
    ])
    result = fetch_smap_l4_harmony_subset(
        15.50, 48.20,
        as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
        earthdata_token="x" * 32,
        session=session,
        sleep=lambda _: None,
    )
    assert result["evidence"]["root_zone_soil_moisture_m3_m3"] == pytest.approx(0.24)
    assert len(session.calls) == 4


def test_smap_harmony_requires_earthdata_token():
    session = HarmonySession([])
    with pytest.raises(SmapL4Error, match="NASA_EARTHDATA_TOKEN_REQUIRED"):
        fetch_smap_l4_harmony_subset(
            15.5, 48.2,
            as_of=datetime(2026, 12, 18, 3, tzinfo=timezone.utc),
            session=session,
        )
    assert session.calls == []


def test_smap_harmony_subset_extractor_supports_1d_coordinates_and_singleton_time_dimension():
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as handle:
        handle.create_dataset("Grid/lat", data=np.array([15.45, 15.55], dtype="float32"))
        handle.create_dataset("Grid/lon", data=np.array([48.15, 48.25], dtype="float32"))
        group = handle.create_group("Geophysical_Data")
        root = group.create_dataset(
            "sm_rootzone",
            data=np.array([[[0.21, 0.24], [0.26, 0.28]]], dtype="float32"),
        )
        root.attrs["units"] = "m3 m-3"
        root.attrs["_FillValue"] = -9999.0
        surface = group.create_dataset(
            "sm_surface",
            data=np.array([[[0.18, 0.20], [0.22, 0.23]]], dtype="float32"),
        )
        surface.attrs["units"] = "m3 m-3"
        surface.attrs["_FillValue"] = -9999.0
    evidence = _extract_hdf5(buffer.getvalue(), 15.45, 48.25, "subset.nc4")
    assert evidence["root_zone_soil_moisture_m3_m3"] == pytest.approx(0.24)
    assert evidence["surface_soil_moisture_m3_m3"] == pytest.approx(0.20)


def test_smap_polygon_summary_reports_cell_centres_without_claiming_area_weighted_mean():
    from smap_l4_client import summarize_smap_l4_polygon_cells
    geometry = {
        "type": "Polygon",
        "coordinates": [[[48.14, 15.44], [48.31, 15.44], [48.31, 15.61],
                         [48.14, 15.61], [48.14, 15.44]]],
    }
    result = summarize_smap_l4_polygon_cells(
        make_hdf5(), geometry, "SMAP_L4_SM_gph_20261218T000000_Vv8010_001.h5"
    )
    assert result["spatial_method"] == "CELL_CENTRE_IN_POLYGON_UNWEIGHTED"
    assert result["spatial_support_status"] == "PARTIAL_SPATIAL_SUPPORT"
    assert result["valid_cell_count"] == 4
    assert result["root_zone_mean_m3_m3"] == pytest.approx(0.2475)
    assert result["surface_mean_m3_m3"] == pytest.approx(0.2075)
    assert result["operational_recommendation_allowed"] is False


def test_smap_polygon_with_no_cell_centres_returns_partial_without_centroid_proxy():
    from smap_l4_client import summarize_smap_l4_polygon_cells
    geometry = {
        "type": "Polygon",
        "coordinates": [[[48.196, 15.496], [48.199, 15.496], [48.199, 15.499],
                         [48.196, 15.499], [48.196, 15.496]]],
    }
    result = summarize_smap_l4_polygon_cells(make_hdf5(), geometry, "granule")
    assert result["spatial_support_status"] == "PARTIAL_SPATIAL_SUPPORT"
    assert result["expected_cell_centres_in_polygon"] == 0
    assert result["valid_cell_count"] == 0
    assert result["root_zone_mean_m3_m3"] is None
    assert result["surface_mean_m3_m3"] is None


def test_smap_polygon_summary_rejects_invalid_or_non_wgs84_geometry():
    from smap_l4_client import summarize_smap_l4_polygon_cells
    with pytest.raises(SmapL4Error, match="valid and non-empty"):
        summarize_smap_l4_polygon_cells(make_hdf5(), {
            "type": "Polygon", "coordinates": [[[48, 15], [49, 16], [48, 16], [49, 15], [48, 15]]]
        }, "granule")
    with pytest.raises(SmapL4Error, match="WGS84"):
        summarize_smap_l4_polygon_cells(make_hdf5(), {
            "type": "Polygon", "coordinates": [[[200, 15], [201, 15], [201, 16], [200, 16], [200, 15]]]
        }, "granule")


def test_smap_polygon_support_counts_expected_centres_and_variable_nodata_separately():
    from smap_l4_client import summarize_smap_l4_polygon_cells
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as handle:
        lat = np.array([[15.45, 15.50], [15.55, 15.60]], dtype="float32")
        lon = np.array([[48.15, 48.20], [48.25, 48.30]], dtype="float32")
        handle.create_dataset("cell_lat", data=lat)
        handle.create_dataset("cell_lon", data=lon)
        group = handle.create_group("Geophysical_Data")
        root = group.create_dataset("sm_rootzone", data=np.array([[0.21, -9999.0], [0.26, 0.28]], dtype="float32"))
        root.attrs["_FillValue"] = -9999.0
        surface = group.create_dataset("sm_surface", data=np.array([[0.18, 0.20], [-9999.0, 0.23]], dtype="float32"))
        surface.attrs["_FillValue"] = -9999.0
    geometry = {
        "type": "Polygon",
        "coordinates": [[[48.14, 15.44], [48.31, 15.44], [48.31, 15.61],
                         [48.14, 15.61], [48.14, 15.44]]],
    }
    result = summarize_smap_l4_polygon_cells(buffer.getvalue(), geometry, "granule")
    assert result["expected_cell_centres_in_polygon"] == 4
    assert result["root_zone_valid_cell_count"] == 3
    assert result["root_zone_valid_fraction"] == pytest.approx(0.75)
    assert result["surface_valid_cell_count"] == 3
    assert result["surface_valid_fraction"] == pytest.approx(0.75)
    assert result["root_zone_mean_m3_m3"] == pytest.approx((0.21 + 0.26 + 0.28) / 3)
    assert result["surface_mean_m3_m3"] == pytest.approx((0.18 + 0.20 + 0.23) / 3)
