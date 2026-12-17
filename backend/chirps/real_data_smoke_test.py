"""Live integration test for direct CHIRPS v3 COG and independent providers.

The CHIRPS v3 direct COG test is authoritative for this workflow.
ClimateSERV CHIRPS v2 and Open-Meteo are optional independent comparisons;
neither can substitute for or make the CHIRPS v3 test pass.
"""
from __future__ import annotations

import json
from datetime import date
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

LONGITUDE = 49.124
LATITUDE = 14.543
START_DATE = date(2025, 11, 1)
END_DATE = date(2025, 11, 3)
REPORT_PATH = Path("real_data_report.json")

GEOMETRY = {
    "type": "Point",
    "coordinates": [LONGITUDE, LATITUDE],
}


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
        report["sources"]["chirps_v3_direct_cog"] = {
            "status": "failed",
            "error": primary_error,
        }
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
        report["sources"]["open_meteo_independent_comparison"] = {
            "status": "passed",
            "result": comparison,
        }
        print("Open-Meteo independent comparison passed.", flush=True)
    except (OpenMeteoError, ValueError) as exc:
        report["sources"]["open_meteo_independent_comparison"] = {
            "status": "unavailable",
            "error": str(exc),
        }
        print(f"Open-Meteo comparison unavailable: {exc}", flush=True)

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
    rsm_point = {
        "type": "Point",
        "coordinates": [LONGITUDE, LATITUDE],
    }
    for mapset_code in ("L2-RSM-D", "L1-RSM-D"):
        try:
            wapor_rsm_client = WaPORV3Client(
                timeout_seconds=5, max_pages=20
            )
            rsm_rasters = wapor_rsm_client.list_rasters(mapset_code)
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
            # Reuse the exact latest raster already discovered above; avoid
            # a second full catalogue traversal inside sample_point.
            wapor_rsm_client.select_raster = (
                lambda selected_mapset, selected_code=None: latest_raster
            )
            point_sample = wapor_rsm_client.sample_point(
                mapset_code,
                rsm_point,
                raster_code=latest_raster.raster_code,
            )
            rsm_catalogues[mapset_code] = {
                "status": "passed",
                "raster_count": len(rsm_rasters),
                "first_raster_code": rsm_rasters[0].raster_code,
                "latest_raster_code": latest_raster.raster_code,
                "latest_raster_metadata": metadata_summary,
                "point_sample": point_sample,
            }
            print(
                f"WaPOR {mapset_code}: {len(rsm_rasters)} rasters; "
                f"latest {latest_raster.raster_code}; "
                f"point sample {point_sample['value']} {point_sample['unit']}; "
                f"period {point_sample['temporal_support']}.",
                flush=True,
            )
        except (WaPORClientError, ValueError) as exc:
            rsm_catalogues[mapset_code] = {
                "status": "unavailable",
                "error": str(exc),
            }
            print(f"WaPOR {mapset_code} point sampling unavailable: {exc}", flush=True)

    report["sources"]["wapor_rsm_raster_catalogues"] = {
        "status": (
            "passed" if any(
                item.get("status") == "passed"
                for item in rsm_catalogues.values()
            ) else "unavailable"
        ),
        "mapsets": rsm_catalogues,
        "note": (
            "The containing pixel at the saved farm coordinate is sampled "
            "as contextual remote-sensing evidence, not a parcel mean or "
            "measured root-zone moisture."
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

    report["overall_status"] = (
        "passed" if primary_error is None else "failed"
    )
    report["scientific_guardrail"] = (
        "CHIRPS v3 rnl, ClimateSERV CHIRPS v2 lineage, and Open-Meteo are "
        "separate source records. No substitution or cross-labeling occurs. "
        "CHIRPS v3 daily values are pentad-constrained disaggregations, not "
        "independent daily gauge-blended observations. Raw precipitation is "
        "not effective rainfall."
    )

    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    print(f"Validation report written to {REPORT_PATH.resolve()}", flush=True)

    if primary_error is not None:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
