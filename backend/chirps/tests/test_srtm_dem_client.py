from __future__ import annotations

import io
import zipfile

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from srtm_dem_client import (
    SrtmDownloadError,
    build_projected_dem_mosaic,
    discover_srtm_tiles,
    download_srtm_tiles,
)


class FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.requested = None

    def get(self, url, **kwargs):
        self.requested = (url, kwargs)
        return FakeResponse(self.payload)


def test_cmr_discovery_accepts_only_official_srtm_tile_urls():
    session = FakeSession({
        "feed": {"entry": [
            {"id": "G1", "links": [
                {"rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                 "href": "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/SRTMGL1.003/N15E048.SRTMGL1.hgt/N15E048.SRTMGL1.hgt.zip"}
            ]},
            {"id": "G2", "links": [
                {"rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                 "href": "https://evil.example/N15E049.SRTMGL1.hgt.zip"}
            ]},
            {"id": "G3", "OnlineAccessURLs": [
                {"URL": "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/SRTMGL1.003/N15E049.SRTMGL1.hgt/N15E049.SRTMGL1.hgt.zip"}
            ]},
        ]}
    })
    tiles = discover_srtm_tiles((48, 14, 49, 15), session=session)
    assert len(tiles) == 2
    assert tiles[0]["filename"] == "N15E048.SRTMGL1.hgt.zip"
    assert tiles[0]["product"] == "SRTMGL1.003"
    assert session.requested[1]["params"]["short_name"] == "SRTMGL1"


def test_rejects_bbox_outside_bounds_and_oversized_bbox():
    with pytest.raises(SrtmDownloadError):
        discover_srtm_tiles((48, 14, 49, 95), session=FakeSession({"feed": {"entry": []}}))
    with pytest.raises(SrtmDownloadError, match="too large"):
        discover_srtm_tiles((0, 0, 10, 10), session=FakeSession({"feed": {"entry": []}}))


def test_projected_mosaic_preserves_metric_grid_and_source_tags(tmp_path):
    source = tmp_path / "source_dem.tif"
    with rasterio.open(
        source, "w", driver="GTiff", height=12, width=12, count=1,
        dtype="int16", crs="EPSG:4326",
        transform=from_origin(48.0, 15.0, 0.0001, 0.0001), nodata=-32768,
    ) as ds:
        ds.write(np.arange(144, dtype="int16").reshape(12, 12), 1)
        ds.set_band_unit(1, "m")
    output = tmp_path / "projected.tif"
    result = build_projected_dem_mosaic(
        [source], output, target_crs="EPSG:32638", resolution_m=30,
    )
    assert output.exists()
    assert result["crs"] == "EPSG:32638"
    assert result["vertical_datum"] == "EGM96 geoid"
    with rasterio.open(output) as ds:
        assert ds.crs.to_string() == "EPSG:32638"
        assert ds.units[0] == "m"
        assert ds.tags()["source_id"] == "nasa_srtm_gl1_v003"


def test_projected_mosaic_rejects_geographic_target(tmp_path):
    source = tmp_path / "source_dem.tif"
    with rasterio.open(
        source, "w", driver="GTiff", height=2, width=2, count=1,
        dtype="int16", crs="EPSG:4326",
        transform=from_origin(48.0, 15.0, 0.0001, 0.0001), nodata=-32768,
    ) as ds:
        ds.write(np.ones((2, 2), dtype="int16"), 1)
        ds.set_band_unit(1, "m")
    with pytest.raises(SrtmDownloadError, match="projected"):
        build_projected_dem_mosaic([source], tmp_path / "x.tif", target_crs="EPSG:4326")



class DownloadFakeResponse(FakeResponse):
    def __init__(self, payload=None, archive=None):
        super().__init__(payload)
        self.archive = archive

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield self.archive


class DownloadFakeSession:
    def __init__(self, archive):
        self.archive = archive
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "cmr.earthdata.nasa.gov" in url:
            return DownloadFakeResponse(payload={
                "feed": {"entry": [{
                    "id": "G1",
                    "links": [{
                        "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
                        "href": "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/SRTMGL1.003/N15E048.SRTMGL1.hgt/N15E048.SRTMGL1.hgt.zip",
                    }],
                }]}
            })
        return DownloadFakeResponse(archive=self.archive)


def test_download_srtm_tiles_returns_validated_bbox_and_hgt(tmp_path):
    hgt = np.zeros((3601, 3601), dtype=">i2").tobytes()
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("N15E048.SRTMGL1.hgt", hgt)
    session = DownloadFakeSession(archive_buffer.getvalue())
    result = download_srtm_tiles(
        (48.1, 14.1, 48.2, 14.2),
        tmp_path,
        token="x" * 32,
        session=session,
    )
    assert result["requested_bbox_wgs84"] == [48.1, 14.1, 48.2, 14.2]
    assert result["tile_count"] == 1
    assert (tmp_path / "N15E048.SRTMGL1.hgt").exists()
