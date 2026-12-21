"""Live integration test for direct CHIRPS v3 COG and independent providers.

The CHIRPS v3 direct COG test is authoritative for this workflow.
ClimateSERV CHIRPS v2 and Open-Meteo are optional independent comparisons;
neither can substitute for or make the CHIRPS v3 test pass.
"""
from __future__ import annotations

import json
import os
import tempfile

import rasterio
import requests
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from chirps_v3_remote import (
    ChirpsV3RemoteError,
    fetch_daily_geometry,
)
from copernicus_stac import (
    CopernicusStacError,
    search_items as search_copernicus_items,
)
from climateserv_client import ClimateServClient, ClimateServError
from open_meteo_rainfall import OpenMeteoError, fetch_daily_rainfall
from soilgrids_wcs import (
    SOILGRIDS_MAPS,
    SoilGridsWcsError,
    _coverage_bbox_projected,
    _fetch_coverage_bytes,
    _sample_coverage,
)
from wapor_v3_client import WaPORClientError, WaPORV3Client
from nasa_power_daily import NasaPowerError, fetch_nasa_power_daily
from nasa_power_smap_daily import NasaPowerSmapError, fetch_nasa_power_smap_daily
from gpm_imerg_client import GpmImergError, fetch_gpm_imerg_final_daily
from gpm_imerg_half_hourly import (
    GpmImergHalfHourlyError,
    fetch_gpm_imerg_final_half_hourly,
    fetch_gpm_imerg_half_hourly_run,
)
from copernicus_swi_client import (
    COLLECTION_ID as COPERNICUS_SWI_COLLECTION_ID,
    _get_access_token as get_copernicus_access_token,
    CopernicusSwiError,
    fetch_copernicus_swi_daily,
)
from smap_l4_client import SmapL4Error, fetch_smap_l4_harmony_subset
from srtm_dem_client import SrtmDownloadError, download_srtm_tiles
from gpm_imerg_basin_aggregator import (
    GpmImergBasinAggregationError,
    fetch_gpm_imerg_basin_half_hourly,
)

LONGITUDE = 49.124
LATITUDE = 14.543
START_DATE = date(2025, 11, 1)
END_DATE = date(2025, 11, 3)
REPORT_PATH = Path("real_data_report.json")
# A bounded Yemen test AOI for live polygon-subset plumbing only. This is
# not represented as a farmer's registered parcel or field-validation site.
SMAP_TEST_POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [LONGITUDE - 0.05, LATITUDE - 0.05],
        [LONGITUDE + 0.05, LATITUDE - 0.05],
        [LONGITUDE + 0.05, LATITUDE + 0.05],
        [LONGITUDE - 0.05, LATITUDE + 0.05],
        [LONGITUDE - 0.05, LATITUDE - 0.05],
    ]],
}


def _json_safe(value):
    """Convert provider/raster objects into strict JSON-safe report values.

    Preserve standard containers and scalar values. For geospatial objects,
    prefer their GeoJSON interface; for numeric array/scalar types, use
    tolist()/item(). Unknown library objects are represented explicitly
    rather than crashing the entire live validation report.
    """
    import math
    from datetime import date, datetime
    from pathlib import Path as FilePath

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, FilePath):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    geo_interface = getattr(value, "__geo_interface__", None)
    if geo_interface is not None:
        return _json_safe(geo_interface)
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return _json_safe(tolist())
        except (TypeError, ValueError):
            pass
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_safe(item())
        except (TypeError, ValueError):
            pass
    return {
        "__type__": f"{type(value).__module__}.{type(value).__qualname__}",
        "representation": str(value)[:1000],
    }

GEOMETRY = {
    "type": "Point",
    "coordinates": [LONGITUDE, LATITUDE],
}


def _is_external_transport_outage(error_text):
    """Distinguish provider/network outages from payload or code defects."""
    message = str(error_text).lower()
    transport_markers = (
        "failed to connect",
        "couldn't connect to server",
        "could not connect to server",
        "connection timed out",
        "operation timed out",
        "temporary failure in name resolution",
        "could not resolve host",
        "name or service not known",
        "connection refused",
        "connection reset by peer",
        # CHC's public archive returned HTTP 403 to the hosted CI runner.
        # Treat provider-side access denial as degraded external availability,
        # not as proof that the raster payload or extraction algorithm is wrong.
        "http response code: 403",
        "http response code: 429",
        "http response code: 500",
        "http response code: 502",
        "http response code: 503",
        "http response code: 504",
        "server returned 429",
        "server returned 500",
        "server returned 502",
        "server returned 503",
        "server returned 504",
    )
    if "http response code: 403" in message:
        # A 403 is not generically a network outage: it may be a credential or
        # authorization failure. Only the explicitly identified public CHC
        # archive response is classified as provider-side access availability.
        return "data.chc.ucsb.edu" in message
    return any(marker in message for marker in transport_markers)


def main():
    report = {
        "test": "RootPulse direct CHIRPS v3 and independent rainfall providers",
        "test_coordinate": {
            "longitude": LONGITUDE,
            "latitude": LATITUDE,
            "geometry": GEOMETRY,
        },
        "period": {
            "start": START_DATE.isoformat(),
            "end": END_DATE.isoformat(),
        },
        "google_earth_engine_used": False,
        "sources": {},
        "overall_status": "failed",
        "authoritative_source": "chirps_v3_direct_cog",
    }

    primary_error = None
    primary_error_is_external_outage = False

    try:
        chirps_v3 = fetch_daily_geometry(
            GEOMETRY,
            START_DATE,
            END_DATE,
            product="rnl",
        )
        if chirps_v3["record_count"] != 3:
            raise AssertionError("Expected exactly three CHIRPS v3 daily records.")
        if chirps_v3["dataset_version"] != "3.0":
            raise AssertionError("Direct rainfall source must be CHIRPS v3.0.")
        if chirps_v3["daily_disaggregation_source"] != "ECMWF ERA5 reanalysis":
            raise AssertionError("CHIRPS v3 rnl lineage was not preserved.")
        for record in chirps_v3["records"]:
            if record["valid_pixel_count"] not in (0, 1):
                raise AssertionError("Point extraction returned an invalid pixel count.")

        report["sources"]["chirps_v3_direct_cog"] = {
            "status": "passed",
            "result": chirps_v3,
        }
        print("Direct CHIRPS v3 remote COG integration passed.", flush=True)

    except (ChirpsV3RemoteError, AssertionError, ValueError) as exc:
        primary_error = str(exc)
        primary_error_is_external_outage = _is_external_transport_outage(primary_error)
        report["sources"]["chirps_v3_direct_cog"] = {
            "status": (
                "unavailable_external_transport"
                if primary_error_is_external_outage else "failed"
            ),
            "error": primary_error,
        }
        if primary_error_is_external_outage:
            print(
                f"::warning::CHIRPS v3 provider transport unavailable; "
                f"recording degraded live status without failing code CI: {exc}",
                flush=True,
            )
        else:
            print(f"Direct CHIRPS v3 integration failed: {exc}", flush=True)

    try:
        legacy = ClimateServClient().fetch_daily_point(
            LONGITUDE,
            LATITUDE,
            START_DATE,
            END_DATE,
        )
        report["sources"]["climateserv_chirps_v2_legacy"] = {
            "status": "passed",
            "result": legacy,
            "note": (
                "Legacy CHIRPS v2 lineage. This provider is not a fallback "
                "for the direct CHIRPS v3 source."
            ),
        }
        print("Legacy ClimateSERV comparison passed.", flush=True)
    except (ClimateServError, ValueError) as exc:
        report["sources"]["climateserv_chirps_v2_legacy"] = {
            "status": "unavailable",
            "error": str(exc),
            "note": "Optional legacy comparison; not a CHIRPS v3 substitute.",
        }
        print(f"Legacy ClimateSERV comparison unavailable: {exc}", flush=True)

    try:
        comparison = fetch_daily_rainfall(
            LONGITUDE,
            LATITUDE,
            START_DATE,
            END_DATE,
        )
        if comparison.get("api_usage_mode") != "NON_COMMERCIAL_FREE_API":
            raise AssertionError(
                "Open-Meteo live check must use the explicitly approved non-commercial free endpoint."
            )
        if comparison.get("data_license") != "CC BY 4.0":
            raise AssertionError("Open-Meteo live check must preserve CC BY 4.0 data licensing.")
        report["sources"]["open_meteo_independent_comparison"] = {
            "status": "passed",
            "result": comparison,
            "licence_check": "NON_COMMERCIAL_FREE_API_CONFIRMED",
        }
        print("Open-Meteo independent comparison passed.", flush=True)
    except (OpenMeteoError, ValueError) as exc:
        report["sources"]["open_meteo_independent_comparison"] = {
            "status": "unavailable",
            "error": str(exc),
        }
        print(f"Open-Meteo comparison unavailable: {exc}", flush=True)

    # NASA POWER is an independent daily meteorology stream, not a
    # substitute for the short-range Open-Meteo forecast or ERA5 reanalysis.
    power_end = datetime.now(timezone.utc).date() - timedelta(days=3)
    power_start = power_end - timedelta(days=2)
    try:
        power = fetch_nasa_power_daily(
            LATITUDE, LONGITUDE, power_start, power_end
        )
        if power.get("source_id") != "nasa_power_daily":
            raise AssertionError("NASA POWER source identity was not preserved.")
        if len(power.get("records", [])) != 3:
            raise AssertionError("NASA POWER did not return the requested three daily records.")
        if power.get("time_standard") != "UTC":
            raise AssertionError("NASA POWER daily timestamps must use UTC.")
        if power.get("et0_provided") is not False:
            raise AssertionError("NASA POWER must not be represented as an ET0 provider.")
        report["sources"]["nasa_power_daily_live"] = {
            "status": "passed",
            "result": power,
            "note": (
                "Independent gridded daily meteorology. Not a field station, "
                "not ET0, not effective rainfall, and not a substitute for "
                "Open-Meteo forecast or ERA5."
            ),
        }
        print("NASA POWER daily live integration passed.", flush=True)
    except (NasaPowerError, AssertionError, ValueError) as exc:
        report["sources"]["nasa_power_daily_live"] = {
            "status": "unavailable",
            "error": str(exc),
            "note": "Optional independent provider check; does not replace primary sources.",
        }
        print(f"NASA POWER daily integration unavailable: {exc}", flush=True)

    # NASA POWER's public HY daily aliases provide SMAP L4 surface and
    # root-zone volumetric moisture without an Earthdata account. This is a
    # separate daily/regridded pathway, not the native 3-hourly NSIDC stream.
    try:
        smap_power = fetch_nasa_power_smap_daily(
            LATITUDE, LONGITUDE, date(2024, 6, 1), date(2024, 6, 3)
        )
        if smap_power.get("source_id") != "nasa_power_smap_l4_daily":
            raise AssertionError("NASA POWER SMAP source identity was not preserved.")
        if len(smap_power.get("records", [])) != 3:
            raise AssertionError("NASA POWER SMAP did not return three daily records.")
        if smap_power.get("credentials_required") is not False:
            raise AssertionError("NASA POWER SMAP public access was misclassified.")
        valid_moisture_days = sum(
            record.get("RZMC") is not None and record.get("SFMC") is not None
            for record in smap_power["records"]
        )
        smap_power_reference = fetch_nasa_power_smap_daily(
            33.4484, -112.0740, date(2024, 6, 1), date(2024, 6, 3)
        )
        reference_valid_days = sum(
            record.get("RZMC") is not None and record.get("SFMC") is not None
            for record in smap_power_reference.get("records", [])
        )
        report["sources"]["nasa_power_smap_daily_live"] = {
            "status": "passed" if valid_moisture_days else "no_valid_yemen_pixels",
            "valid_yemen_days": valid_moisture_days,
            "yemen_result": smap_power,
            "reference_location": {
                "latitude": 33.4484,
                "longitude": -112.0740,
                "valid_days": reference_valid_days,
                "result": smap_power_reference,
            },
            "note": (
                "Daily SMAP L4-derived volumetric moisture; no-login NASA POWER alias. "
                "The reference point distinguishes an API-wide issue from local pixel/data availability."
            ),
        }
        print(
            "NASA POWER SMAP daily live check: "
            f"Yemen valid days={valid_moisture_days}; reference valid days={reference_valid_days}.",
            flush=True,
        )
    except (NasaPowerSmapError, AssertionError, ValueError) as exc:
        report["sources"]["nasa_power_smap_daily_live"] = {
            "status": "unavailable",
            "error": str(exc),
            "note": "Optional independent SMAP access-path check; direct native NSIDC connector remains separate.",
        }
        print(f"NASA POWER SMAP daily integration unavailable: {exc}", flush=True)

    # Authenticated optional checks are enabled only when the repository
    # owner supplies free provider credentials as GitHub Actions secrets.
    earthdata_token = os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if earthdata_token:
        # Live LP DAAC SRTM access check for a small Yemen bounding box.
        # This validates CMR discovery, Earthdata authorization, ZIP/HGT
        # integrity and the actual 1-arc-second raster header; it does not
        # claim a field-validated watershed or hydraulic flood model.
        try:
            with tempfile.TemporaryDirectory(prefix="rootpulse-srtm-smoke-") as temp_dir:
                srtm_result = download_srtm_tiles(
                    (49.05, 14.50, 49.10, 14.55),
                    temp_dir,
                    token=earthdata_token,
                )
                tile = srtm_result["tiles"][0]
                with rasterio.open(tile["local_path"]) as dem:
                    if dem.width != 3601 or dem.height != 3601:
                        raise ValueError(
                            f"SRTMGL1 tile dimensions are {dem.width}x{dem.height}, expected 3601x3601."
                        )
                    if dem.crs is None or not dem.crs.is_geographic:
                        raise ValueError("SRTMGL1 tile does not expose a geographic CRS.")
                    srtm_header = {
                        "width": dem.width,
                        "height": dem.height,
                        "crs": dem.crs.to_string(),
                        "nodata": dem.nodata,
                        "bounds": list(dem.bounds),
                    }
            report["sources"]["nasa_srtm_gl1_yemen_live"] = {
                "status": "passed",
                "product": "SRTMGL1.003",
                "tile_count": srtm_result["tile_count"],
                "tile": tile["filename"],
                "raster_header": srtm_header,
                "note": "Live tile access and raster-header check only; no watershed calibration or flood prediction is claimed.",
            }
            print(
                f"NASA SRTMGL1 Yemen tile passed: {tile['filename']} "
                f"{json.dumps(srtm_header, default=str)}",
                flush=True,
            )
        except Exception as exc:
            report["sources"]["nasa_srtm_gl1_yemen_live"] = {
                "status": "failed",
                "error": str(exc),
                "note": "Configured Earthdata credentials require a successful SRTM access check.",
            }
            print(f"NASA SRTMGL1 Yemen live access failed: {exc}", flush=True)

        # Validate the basin-average IMERG path separately from point sampling.
        try:
            basin_geometry = {
                "type": "Polygon",
                "coordinates": [[
                    [49.074, 14.493], [49.174, 14.493], [49.174, 14.593],
                    [49.074, 14.593], [49.074, 14.493],
                ]],
            }
            basin_rainfall = fetch_gpm_imerg_basin_half_hourly(
                basin_geometry,
                catchment_id="ROOTPULSE_LIVE_SMOKE_YEMEN",
                target_start=datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
                run_type="FINAL",
                max_lag_hours=0,
                earthdata_token=earthdata_token,
            )
            basin_evidence = basin_rainfall["evidence"]
            if basin_evidence.get("valid_cell_count", 0) <= 0:
                raise ValueError("IMERG basin aggregation returned no valid grid cells.")
            report["sources"]["gpm_imerg_final_basin_half_hourly_live"] = {
                "status": "passed",
                "source_id": basin_rainfall["source_id"],
                "product_id": basin_rainfall["product_id"],
                "run_type": basin_rainfall["run_type"],
                "granule_id": basin_rainfall["granule_id"],
                "spatial_support": basin_rainfall["spatial_support"],
                "catchment_id": basin_rainfall["catchment_id"],
                "evidence": basin_evidence,
                "note": (
                    "Live basin-area rainfall aggregation. If coverage is partial, "
                    "the downstream flash-flood screen remains NOT_ASSESSED."
                ),
            }
            print(
                "IMERG basin-area aggregation passed: "
                + json.dumps(_json_safe(basin_evidence), ensure_ascii=False),
                flush=True,
            )
        except Exception as exc:
            report["sources"]["gpm_imerg_final_basin_half_hourly_live"] = {
                "status": "failed",
                "error": str(exc),
            }
            print(f"IMERG basin-area aggregation failed: {exc}", flush=True)

        # Read the live Harmony capability registry before requesting variable
        # subsets. The returned UMM-Var names are authoritative; HDF5 group
        # paths are not assumed to be Harmony variable identifiers.
        try:
            capabilities_response = requests.get(
                "https://harmony.earthdata.nasa.gov/capabilities",
                params={"shortName": "SPL4SMGP", "version": 3},
                timeout=(10, 30),
            )
            capabilities_response.raise_for_status()
            capabilities = capabilities_response.json()
            variables = capabilities.get("variables", [])
            report["sources"]["nasa_smap_l4_capabilities_probe"] = {
                "status": "passed" if isinstance(variables, list) and variables else "no_variables_returned",
                "short_name": capabilities.get("shortName"),
                "concept_id": capabilities.get("conceptId"),
                "variables": variables,
                "services": capabilities.get("services", []),
            }
            print(
                "NASA Harmony SPL4SMGP capabilities: "
                + json.dumps(variables, ensure_ascii=False, default=str),
                flush=True,
            )
        except (requests.RequestException, ValueError, AttributeError) as exc:
            report["sources"]["nasa_smap_l4_capabilities_probe"] = {
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
            }
        try:
            smap_native = fetch_smap_l4_harmony_subset(
                LATITUDE, LONGITUDE,
                as_of=datetime.now(timezone.utc),
                lookback_hours=168,
                earthdata_token=earthdata_token,
                geometry=SMAP_TEST_POLYGON,
            )
            if smap_native.get("source_id") != "nasa_smap_l4_smgp_v8_harmony_subset":
                raise AssertionError("Native SMAP Harmony source identity was not preserved.")
            evidence = smap_native.get("evidence", {})
            if not (
                isinstance(evidence.get("root_zone_soil_moisture_m3_m3"), (int, float))
                and isinstance(evidence.get("surface_soil_moisture_m3_m3"), (int, float))
            ):
                raise AssertionError("Native SMAP Harmony returned no valid root-zone/surface moisture.")
            polygon_evidence = smap_native.get("polygon_evidence")
            if not isinstance(polygon_evidence, dict):
                raise AssertionError("Native SMAP Harmony returned no polygon evidence for the test AOI.")
            if (
                polygon_evidence.get("spatial_method") != "CELL_CENTRE_IN_POLYGON_UNWEIGHTED"
                or polygon_evidence.get("spatial_support_status") != "PARTIAL_SPATIAL_SUPPORT"
                or polygon_evidence.get("operational_recommendation_allowed") is not False
            ):
                raise AssertionError("Native SMAP polygon evidence lost its conservative spatial-support limits.")
            report["sources"]["nasa_smap_l4_harmony_live"] = {
                "status": "passed",
                "result": smap_native,
                "note": "Live Harmony request includes a bounded Yemen test AOI polygon. Polygon values are unweighted native cell-centre samples at ~9 km, not an area-weighted parcel mean, field observation, or field validation.",
            }
        except (SmapL4Error, AssertionError, ValueError) as exc:
            report["sources"]["nasa_smap_l4_harmony_live"] = {
                "status": "unavailable",
                "error": str(exc),
            }

        try:
            imerg = fetch_gpm_imerg_final_daily(
                LATITUDE, LONGITUDE, date(2025, 9, 30),
                as_of=datetime.now(timezone.utc).date(),
                lookback_days=730,
                earthdata_token=earthdata_token,
            )
            if imerg.get("source_id") != "gpm_imerg_final_daily_v07":
                raise AssertionError("IMERG daily source identity was not preserved.")
            if imerg.get("raw_precipitation_is_effective_rainfall") is not False:
                raise AssertionError("IMERG daily precipitation was mislabelled as effective rainfall.")
            report["sources"]["gpm_imerg_final_daily_live"] = {
                "status": "passed",
                "result": imerg,
                "note": "Final daily historical rainfall-rate context; not near-real-time and not effective rainfall.",
            }
        except (GpmImergError, AssertionError, ValueError) as exc:
            report["sources"]["gpm_imerg_final_daily_live"] = {
                "status": "unavailable",
                "error": str(exc),
            }

        # Verify the low-latency Early and Late products separately
        # using conservative publication buffers; never substitute one run
        # for another and never blend the estimates.
        live_now = datetime.now(timezone.utc)
        for run_name, buffer_hours, max_lag_hours in (("EARLY", 5.5, 6.0), ("LATE", 15.5, 12.0)):
            cutoff = live_now - timedelta(hours=buffer_hours)
            target_start = cutoff.replace(
                minute=30 if cutoff.minute >= 30 else 0,
                second=0,
                microsecond=0,
            )
            source_key = f"gpm_imerg_{run_name.lower()}_half_hourly_live"
            try:
                run_data = fetch_gpm_imerg_half_hourly_run(
                    LATITUDE, LONGITUDE, target_start,
                    run_type=run_name,
                    max_lag_hours=max_lag_hours,
                    earthdata_token=earthdata_token,
                )
                expected_id = f"gpm_imerg_{run_name.lower()}_half_hourly_v07"
                if run_data.get("source_id") != expected_id or run_data.get("run_type") != run_name:
                    raise AssertionError(f"IMERG {run_name} source identity was not preserved.")
                if run_data.get("raw_precipitation_is_effective_rainfall") is not False:
                    raise AssertionError(f"IMERG {run_name} was mislabelled as effective rainfall.")
                actual_start = datetime.fromisoformat(
                    run_data.get("evidence", {}).get("time_start_utc", "").replace("Z", "+00:00")
                )
                staleness_hours = (target_start - actual_start.astimezone(timezone.utc)).total_seconds() / 3600
                if staleness_hours < 0 or staleness_hours > max_lag_hours:
                    raise AssertionError(f"IMERG {run_name} interval exceeded its permitted staleness.")
                run_data["validated_staleness_hours"] = round(staleness_hours, 3)
                report["sources"][source_key] = {
                    "status": "passed",
                    "result": run_data,
                    "note": f"Live IMERG {run_name} half-hourly product; separate from other runs and not effective rainfall.",
                }
            except (GpmImergHalfHourlyError, AssertionError, ValueError) as exc:
                report["sources"][source_key] = {
                    "status": "unavailable",
                    "error": str(exc),
                }

        try:
            half_hourly = fetch_gpm_imerg_final_half_hourly(
                LATITUDE,
                LONGITUDE,
                datetime(2025, 9, 30, 23, 30, tzinfo=timezone.utc),
                earthdata_token=earthdata_token,
            )
            if half_hourly.get("source_id") != "gpm_imerg_final_half_hourly_v07":
                raise AssertionError("IMERG half-hourly source identity was not preserved.")
            if half_hourly.get("raw_precipitation_is_effective_rainfall") is not False:
                raise AssertionError("IMERG half-hourly precipitation was mislabelled as effective rainfall.")
            report["sources"]["gpm_imerg_final_half_hourly_live"] = {
                "status": "passed",
                "result": half_hourly,
                "note": "Final half-hourly V07B rainfall-rate and interval accumulation; not effective rainfall.",
            }
        except (GpmImergHalfHourlyError, AssertionError, ValueError) as exc:
            report["sources"]["gpm_imerg_final_half_hourly_live"] = {
                "status": "unavailable",
                "error": str(exc),
            }
    else:
        report["sources"]["nasa_smap_l4_harmony_live"] = {
            "status": "auth_required",
            "required_secret": "ROOTPULSE_EARTHDATA_TOKEN",
        }
        report["sources"]["gpm_imerg_final_daily_live"] = {
            "status": "auth_required",
            "required_secret": "ROOTPULSE_EARTHDATA_TOKEN",
        }
        report["sources"]["gpm_imerg_final_half_hourly_live"] = {
            "status": "auth_required",
            "required_secret": "ROOTPULSE_EARTHDATA_TOKEN",
        }
        report["sources"]["gpm_imerg_early_half_hourly_live"] = {
            "status": "auth_required",
            "required_secret": "ROOTPULSE_EARTHDATA_TOKEN",
        }
        report["sources"]["gpm_imerg_late_half_hourly_live"] = {
            "status": "auth_required",
            "required_secret": "ROOTPULSE_EARTHDATA_TOKEN",
        }

    cdse_client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID")
    cdse_client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET")
    if cdse_client_id and cdse_client_secret:
        try:
            # Query the actual BYOC collection metadata, not only the generic
            # product manual. This distinguishes documentation aliases from
            # the band names currently configured in the live collection.
            catalog_token = get_copernicus_access_token(
                requests.Session(), cdse_client_id, cdse_client_secret
            )
            collection_response = requests.get(
                "https://sh.dataspace.copernicus.eu/catalog/v1/collections/"
                + "byoc-" + COPERNICUS_SWI_COLLECTION_ID,
                headers={"Authorization": f"Bearer {catalog_token}"},
                timeout=(10, 30),
            )
            collection_response.raise_for_status()
            collection_metadata = collection_response.json()
            band_summaries = (
                collection_metadata.get("summaries", {}).get("eo:bands", [])
                if isinstance(collection_metadata, dict) else []
            )
            report["sources"]["copernicus_swi_collection_capabilities"] = {
                "status": "passed" if isinstance(band_summaries, list) else "invalid_metadata",
                "collection_id": COPERNICUS_SWI_COLLECTION_ID,
                "band_names": [
                    item.get("name") for item in band_summaries
                    if isinstance(item, dict) and item.get("name")
                ],
                "band_summaries": band_summaries,
            }
            print(
                "Copernicus SWI live collection bands: "
                + json.dumps(
                    report["sources"]["copernicus_swi_collection_capabilities"]["band_names"],
                    ensure_ascii=False,
                ),
                flush=True,
            )
        except (requests.RequestException, ValueError, CopernicusSwiError) as exc:
            report["sources"]["copernicus_swi_collection_capabilities"] = {
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
            }
        try:
            swi = fetch_copernicus_swi_daily(
                LATITUDE, LONGITUDE,
                date(2025, 9, 30),
                client_id=cdse_client_id,
                client_secret=cdse_client_secret,
            )
            if swi.get("is_volumetric_soil_moisture") is not False:
                raise AssertionError("Copernicus SWI was mislabelled as volumetric moisture.")
            if swi.get("t_values_are_temporal_response_days_not_physical_depths") is not True:
                raise AssertionError("Copernicus SWI T-values were mislabelled as soil depths.")
            report["sources"]["copernicus_swi_daily_live"] = {
                "status": "passed",
                "result": swi,
                "quality_flags_available": swi.get("quality_flags_available"),
                "surface_state_flag_available": swi.get("surface_state_flag_available"),
                "note": "1 km CLMS SWI index; the live BYOC collection exposes SWI bands only, while QFLAG/SSF are explicitly unavailable. Not volumetric or direct root-zone moisture.",
            }
        except (CopernicusSwiError, AssertionError, ValueError) as exc:
            report["sources"]["copernicus_swi_daily_live"] = {
                "status": "unavailable",
                "error": str(exc),
            }
    else:
        report["sources"]["copernicus_swi_daily_live"] = {
            "status": "auth_required",
            "required_secrets": [
                "ROOTPULSE_CDSE_CLIENT_ID",
                "ROOTPULSE_CDSE_CLIENT_SECRET",
            ],
        }

    # Probe one real SoilGrids WCS coverage without issuing 36 requests.
    # This validates transport and raster decoding while preserving the full
    # production adapter's quantile/depth coverage workflow separately.
    soil_point = {
        "type": "Point",
        "coordinates": [LONGITUDE, LATITUDE],
    }
    try:
        west, south, east, north = _coverage_bbox_projected(soil_point, "Point")
        soil_content = _fetch_coverage_bytes(
            SOILGRIDS_MAPS["wv0033"],
            "wv0033_0-5cm_Q0.5",
            west,
            south,
            east,
            north,
        )
        soil_sample = _sample_coverage(soil_content, soil_point, "Point")
        report["sources"]["soilgrids_wcs_probe"] = {
            "status": "passed",
            "coverage_id": "wv0033_0-5cm_Q0.5",
            "sample": soil_sample,
            "note": (
                "Single real WCS coverage probe only; this is a static "
                "model prediction, not field-measured soil moisture."
            ),
        }
        print(
            "SoilGrids WCS live coverage probe passed: "
            f"{soil_sample['status']}.",
            flush=True,
        )
    except (SoilGridsWcsError, ValueError) as exc:
        report["sources"]["soilgrids_wcs_probe"] = {
            "status": "unavailable",
            "error": str(exc),
            "note": "Single WCS probe; full depth/quantile ingestion was not attempted.",
        }
        print(f"SoilGrids WCS probe unavailable: {exc}", flush=True)

    # WaPOR metadata discovery is public and requires no token. The global
    # and national RSM catalogues are inspected separately; no raster is
    # auto-selected and no pixel values are interpreted here.
    try:
        wapor_client = WaPORV3Client(timeout_seconds=8, max_pages=10)
        wapor_mapsets = wapor_client.list_mapsets()
        if not wapor_mapsets:
            raise WaPORClientError("WaPOR returned no valid mapsets.")
        report["sources"]["wapor_v3_catalogue"] = {
            "status": "passed",
            "mapset_count": len(wapor_mapsets),
            "mapsets": wapor_mapsets,
            "note": (
                "Catalogue discovery only. No mapset/raster is auto-selected."
            ),
        }
        print(
            "WaPOR v3 mapsets: "
            + "; ".join(
                f"{item['code']} — {item['caption']}" for item in wapor_mapsets
            ),
            flush=True,
        )
    except (WaPORClientError, ValueError) as exc:
        report["sources"]["wapor_v3_catalogue"] = {
            "status": "unavailable",
            "error": str(exc),
        }
        print(f"WaPOR v3 catalogue unavailable: {exc}", flush=True)

    rsm_catalogues = {}
    for mapset_code in ("L1-RSM-D", "L2-RSM-D"):
        try:
            rsm_rasters = WaPORV3Client(
                timeout_seconds=5, max_pages=20
            ).list_rasters(mapset_code)
            if not rsm_rasters:
                raise WaPORClientError(
                    f"WaPOR {mapset_code} returned no raster records."
                )
            latest_raster = rsm_rasters[-1]
            metadata = latest_raster.metadata
            metadata_summary = {
                key: metadata.get(key)
                for key in (
                    "measureCaption", "measureUnit", "extent", "scale",
                    "offset", "updated", "dimensions", "srs",
                    "noDataValue", "width", "height",
                )
                if metadata.get(key) is not None
            }
            rsm_catalogues[mapset_code] = {
                "status": "passed",
                "raster_count": len(rsm_rasters),
                "first_raster_code": rsm_rasters[0].raster_code,
                "latest_raster_code": latest_raster.raster_code,
                "latest_raster_metadata": metadata_summary,
            }
            print(
                f"WaPOR {mapset_code}: {len(rsm_rasters)} rasters; "
                f"latest {latest_raster.raster_code}; "
                f"metadata {json.dumps(metadata_summary, ensure_ascii=False, default=str)}.",
                flush=True,
            )
        except (WaPORClientError, ValueError) as exc:
            rsm_catalogues[mapset_code] = {
                "status": "unavailable",
                "error": str(exc),
            }
            print(f"WaPOR {mapset_code} raster catalogue unavailable: {exc}", flush=True)

    report["sources"]["wapor_rsm_raster_catalogues"] = {
        "status": (
            "passed" if any(
                item.get("status") == "passed"
                for item in rsm_catalogues.values()
            ) else "unavailable"
        ),
        "mapsets": rsm_catalogues,
        "note": (
            "Raster catalogue metadata only. No raster pixels were downloaded "
            "or interpreted as measured root-zone moisture."
        ),
    }

    # Optional live satellite catalogue checks. A catalogue outage does
    # not invalidate the independent CHIRPS v3 rainfall integration result.
    satellite_area = {
        "type": "Polygon",
        "coordinates": [[
            [49.05, 14.50],
            [49.20, 14.50],
            [49.20, 14.65],
            [49.05, 14.65],
            [49.05, 14.50],
        ]],
    }
    for collection, cloud_filter in (
        ("sentinel-2-l2a", 100),
        ("sentinel-1-grd", None),
    ):
        source_key = f"copernicus_{collection.replace('-', '_')}"
        try:
            catalogue = search_copernicus_items(
                satellite_area,
                "2025-11-01T00:00:00Z",
                "2025-11-30T23:59:59Z",
                collection=collection,
                limit=10,
                cloud_cover_max=cloud_filter,
            )
            report["sources"][source_key] = {
                "status": "passed",
                "result": catalogue,
                "note": (
                    "Live catalogue metadata only. This does not download "
                    "imagery or validate vegetation indices."
                ),
            }
            print(
                f"Copernicus {collection} catalogue search passed: "
                f"{catalogue['returned_items']} items.",
                flush=True,
            )
        except (CopernicusStacError, ValueError) as exc:
            report["sources"][source_key] = {
                "status": "unavailable",
                "error": str(exc),
                "note": "Optional live catalogue check; no imagery processing was performed.",
            }
            print(
                f"Copernicus {collection} catalogue unavailable: {exc}",
                flush=True,
            )

    # Authenticated providers are required when their credentials are
    # configured. Never let a successful unrelated source hide an auth/data
    # failure in SMAP, IMERG, or Copernicus SWI.
    configured_authenticated_sources = []
    if earthdata_token:
        configured_authenticated_sources.extend((
            "nasa_smap_l4_harmony_live",
            "nasa_srtm_gl1_yemen_live",
            "gpm_imerg_final_basin_half_hourly_live",
            "gpm_imerg_final_daily_live",
            "gpm_imerg_final_half_hourly_live",
            "gpm_imerg_early_half_hourly_live",
            "gpm_imerg_late_half_hourly_live",
        ))
    if cdse_client_id and cdse_client_secret:
        configured_authenticated_sources.append("copernicus_swi_daily_live")
    authenticated_source_failures = [
        key for key in configured_authenticated_sources
        if report["sources"].get(key, {}).get("status") != "passed"
    ]
    report["authenticated_source_checks"] = {
        "configured_sources": configured_authenticated_sources,
        "failed_sources": authenticated_source_failures,
        "all_configured_sources_passed": not authenticated_source_failures,
    }

    if authenticated_source_failures:
        report["overall_status"] = "failed_authenticated_sources"
    elif primary_error is None:
        report["overall_status"] = "passed"
    elif primary_error_is_external_outage:
        report["overall_status"] = "degraded_external_provider_unavailable"
    else:
        report["overall_status"] = "failed"
    if primary_error is not None:
        report["primary_error_class"] = (
            "external_transport_outage"
            if primary_error_is_external_outage else "data_or_code_validation_failure"
        )
    report["scientific_guardrail"] = (
        "CHIRPS v3 rnl, ClimateSERV CHIRPS v2 lineage, Open-Meteo, and "
        "NASA POWER are separate source records. No cross-provider substitution "
        "or cross-labeling occurs. CHIRPS v3 daily values are pentad-constrained "
        "disaggregations, not independent daily gauge-blended observations. "
        "NASA POWER meteorology and NASA POWER SMAP aliases are gridded model-derived "
        "evidence, not field observations. Native 3-hourly SMAP and daily POWER "
        "SMAP are separate products. Raw precipitation is not effective rainfall."
    )

    REPORT_PATH.write_text(
        json.dumps(_json_safe(report), ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(f"Validation report written to {REPORT_PATH.resolve()}", flush=True)

    if report["overall_status"] in ("failed", "failed_authenticated_sources"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
