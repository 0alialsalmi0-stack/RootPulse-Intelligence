"""Opt-in live acceptance of Sentinel-2 L2A surface-reflectance parcel indicators.

Uses the configured CDSE machine OAuth client, a small non-farm Yemen test AOI,
and one low-cloud scene. The report deliberately prohibits root-zone moisture
or operational irrigation interpretations.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

from copernicus_stac import search_items
from sentinel2_pipeline import (
    Sentinel2ProcessingError,
    has_required_sentinel2_assets,
    process_sentinel2_item,
)


AOI = {
    "type": "Polygon",
    "coordinates": [[
        [49.119, 14.538],
        [49.129, 14.538],
        [49.129, 14.548],
        [49.119, 14.548],
        [49.119, 14.538],
    ]],
}
START = "2025-11-01T00:00:00Z"
END = "2025-11-30T23:59:59Z"
REPORT_PATH = Path(os.getenv("ROOTPULSE_S2_LIVE_REPORT", "sentinel2_live_report.json"))


def run_acceptance() -> dict:
    client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
    client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise Sentinel2ProcessingError(
            "ROOTPULSE_CDSE_CLIENT_ID and ROOTPULSE_CDSE_CLIENT_SECRET are required."
        )

    catalogue = search_items(
        AOI,
        START,
        END,
        collection="sentinel-2-l2a",
        limit=20,
        cloud_cover_max=80,
    )
    candidates = [
        item for item in catalogue.get("items", [])
        if has_required_sentinel2_assets(item)
    ]
    candidates.sort(
        key=lambda item: (
            item.get("cloud_cover_percent") is None,
            item.get("cloud_cover_percent") if item.get("cloud_cover_percent") is not None else 101,
            item.get("acquired_at", ""),
        )
    )
    if not candidates:
        raise Sentinel2ProcessingError(
            "No Sentinel-2 L2A scenes with the required B04/B08/B11/SCL assets intersect the validation AOI."
        )

    failures = []
    with requests.Session() as session:
        for item in candidates[:3]:
            try:
                result = process_sentinel2_item(
                    item,
                    AOI,
                    minimum_valid_pixels=25,
                    session=session,
                )
            except Sentinel2ProcessingError as exc:
                failures.append({
                    "item_id": item.get("item_id"),
                    "error_class": type(exc).__name__,
                    "error": str(exc),
                })
                continue
            if result.get("status") == "USABLE_SURFACE_INDICATORS":
                report = {
                    "test": "RootPulse live Sentinel-2 L2A parcel-indicator acceptance",
                    "provider": "Copernicus Data Space Ecosystem",
                    "status": "PASSED",
                    "collection": "sentinel-2-l2a",
                    "aoi_type": "synthetic_yemen_validation_polygon_not_a_farm",
                    "catalogue_candidates": len(candidates),
                    "selected_scene": {
                        "item_id": item.get("item_id"),
                        "acquired_at": item.get("acquired_at"),
                        "cloud_cover_percent": item.get("cloud_cover_percent"),
                    },
                    "processing_result": result,
                    "scientific_guardrails": {
                        "ndvi_and_ndmi_are_surface_vegetation_indicators": True,
                        "root_zone_soil_moisture_estimated": False,
                        "volumetric_soil_moisture_inferred": False,
                        "irrigation_recommendation_allowed": False,
                        "field_accuracy_validated": False,
                    },
                    "validated_at_utc": datetime.now(timezone.utc).isoformat(),
                    "failed_candidate_attempts": failures,
                }
                REPORT_PATH.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
                    encoding="utf-8",
                )
                return report
            failures.append({
                "item_id": item.get("item_id"),
                "status": result.get("status"),
                "valid_pixel_count": result.get("valid_pixel_count"),
                "total_pixel_count": result.get("total_pixel_count"),
            })

    raise Sentinel2ProcessingError(
        "No tested Sentinel-2 L2A scene produced the minimum valid parcel pixels. "
        + json.dumps(failures, ensure_ascii=False)
    )


if __name__ == "__main__":
    try:
        result = run_acceptance()
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), flush=True)
    except Exception as exc:
        failure = {
            "test": "RootPulse live Sentinel-2 L2A parcel-indicator acceptance",
            "status": "FAILED",
            "error_class": type(exc).__name__,
            "error": str(exc),
            "scientific_note": "No Sentinel-2 indicator is a direct root-zone soil-moisture measurement or an irrigation recommendation.",
        }
        REPORT_PATH.write_text(
            json.dumps(failure, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        print(json.dumps(failure, ensure_ascii=False, indent=2), flush=True)
        raise
