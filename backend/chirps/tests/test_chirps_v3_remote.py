from datetime import date

import pytest

from chirps import chirps_v3_remote

import chirps_v3_remote


def test_builds_official_chirps_v3_remote_cog_urls():
    assert chirps_v3_remote.build_daily_cog_url(
        date(2025, 11, 2), "rnl"
    ) == (
        "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/"
        "daily/final/rnl/cogs/2025/"
        "chirps-v3.0.rnl.2025.11.02.cog"
    )
    assert chirps_v3_remote.build_daily_cog_url(
        date(1998, 1, 1), "sat"
    ).endswith("/daily/final/sat/cogs/1998/chirps-v3.0.sat.1998.01.01.cog")


@pytest.mark.parametrize("product", ["bad", "", None])
def test_rejects_unknown_product(product):
    with pytest.raises(ValueError):
        chirps_v3_remote.build_daily_cog_url(date(2025, 1, 1), product)


def test_sat_product_rejects_dates_before_1998():
    with pytest.raises(ValueError):
        chirps_v3_remote.build_daily_cog_url(date(1997, 12, 31), "sat")


def test_rejects_invalid_date_range_and_more_than_31_days():
    with pytest.raises(ValueError):
        chirps_v3_remote.fetch_daily_geometry(
            {"type": "Point", "coordinates": [49.1, 14.5]},
            date(2025, 2, 2),
            date(2025, 2, 1),
        )
    with pytest.raises(ValueError):
        chirps_v3_remote.fetch_daily_geometry(
            {"type": "Point", "coordinates": [49.1, 14.5]},
            date(2025, 1, 1),
            date(2025, 2, 1),
        )


def test_remote_daily_extraction_preserves_product_lineage(monkeypatch):
    calls = []

    def fake_extract(path, geometry):
        calls.append((path, geometry))
        return {
            "pixel_count": 1,
            "valid_pixel_count": 1,
            "precipitation_mean_mm": 2.5,
            "precipitation_max_mm": 2.5,
            "spatial_aggregation": "single_containing_pixel",
            "sampling_method": "containing_pixel",
            "raster_crs": "EPSG:4326",
            "raster_resolution": [0.05, 0.05],
            "raster_nodata": -9999,
            "raster_width": 7200,
            "raster_height": 3600,
        }

    monkeypatch.setattr(
        chirps_v3_remote,
        "extract_raster",
        fake_extract,
    )
    geometry = {"type": "Point", "coordinates": [49.124, 14.543]}

    result = chirps_v3_remote.fetch_daily_geometry(
        geometry,
        date(2025, 11, 1),
        date(2025, 11, 2),
        "sat",
    )

    assert len(calls) == 2
    assert calls[0][0].startswith(
        "/vsicurl/https://data.chc.ucsb.edu/products/CHIRPS/v3.0/"
    )
    assert result["dataset_version"] == "3.0"
    assert result["daily_disaggregation_source"] == "NASA IMERG Late V07"
    assert result["record_count"] == 2
    assert result["records"][0]["date"] == "2025-11-01"
    assert result["records"][0]["source_sha256"] is None
    assert "pentadal total" in result["records"][0]["daily_interpretation"]
    assert any("not effective rainfall" in item for item in result["methodological_notes"])


def test_rnl_metadata_identifies_era5(monkeypatch):
    monkeypatch.setattr(
        chirps_v3_remote,
        "extract_raster",
        lambda path, geometry: {
            "pixel_count": 1,
            "valid_pixel_count": 1,
            "precipitation_mean_mm": 0.0,
            "precipitation_max_mm": 0.0,
            "spatial_aggregation": "single_containing_pixel",
            "sampling_method": "containing_pixel",
            "raster_crs": "EPSG:4326",
            "raster_resolution": [0.05, 0.05],
            "raster_nodata": -9999,
            "raster_width": 7200,
            "raster_height": 3600,
        },
    )
    result = chirps_v3_remote.fetch_daily_geometry(
        {"type": "Point", "coordinates": [49.124, 14.543]},
        date(1981, 1, 1),
        date(1981, 1, 1),
        "rnl",
    )
    assert result["daily_disaggregation_source"] == "ECMWF ERA5 reanalysis"


def test_remote_cog_error_preserves_deepest_gdal_cause(monkeypatch):
    def fail_extract(path, geometry):
        try:
            raise OSError("HTTP response did not support byte-range reads")
        except OSError as root:
            raise chirps_v3_remote.ChirpsProcessingError(
                "Raster processing failed: chirps-v3.0.rnl.2025.11.01.cog"
            ) from root

    monkeypatch.setattr(chirps_v3_remote, "extract_raster", fail_extract)

    with pytest.raises(
        chirps_v3_remote.ChirpsV3RemoteError,
        match="OSError: HTTP response did not support byte-range reads",
    ):
        chirps_v3_remote.fetch_daily_geometry(
            {"type": "Point", "coordinates": [49.124, 14.543]},
            date(2025, 11, 1),
            date(2025, 11, 1),
            "rnl",
        )

def test_remote_cog_uses_bounded_connection_and_read_timeouts(monkeypatch):
    captured = {}

    class CaptureEnv:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    monkeypatch.setattr(chirps_v3_remote.rasterio, "Env", CaptureEnv)
    monkeypatch.setattr(
        chirps_v3_remote,
        "extract_raster",
        lambda path, geometry: {
            "pixel_count": 1,
            "valid_pixel_count": 1,
            "precipitation_mean_mm": 1.0,
            "precipitation_max_mm": 1.0,
            "precipitation_unit": "mm/day",
            "spatial_aggregation": "single_containing_pixel",
            "sampling_method": "containing_pixel",
            "raster_crs": "EPSG:4326",
            "raster_resolution": [0.05, 0.05],
            "raster_nodata": -9999,
            "raster_width": 7200,
            "raster_height": 3600,
        },
    )
    chirps_v3_remote.fetch_daily_geometry(
        {"type": "Point", "coordinates": [49.124, 14.543]},
        date(2025, 11, 1),
        date(2025, 11, 1),
        "rnl",
    )

    assert captured["GDAL_HTTP_CONNECTTIMEOUT"] == "15"
    assert captured["GDAL_HTTP_TIMEOUT"] == "45"
    assert captured["GDAL_HTTP_MAX_RETRY"] == "1"
