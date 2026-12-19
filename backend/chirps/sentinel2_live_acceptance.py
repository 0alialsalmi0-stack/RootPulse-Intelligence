"""Live acceptance of Sentinel-2 L2A surface indicators via CDSE Process API."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from copernicus_stac import search_items
from sentinelhub_process_client import (
    SentinelHubProcessError,
    fetch_sentinel2_surface_indicators,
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
    if not os.getenv("ROOTPULSE_CDSE_CLIENT_ID") or not os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET"):
        raise SentinelHubProcessError(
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
    candidates = list(catalogue.get("items", []))
    candidates.sort(
        key=lambda item: (
            item.get("cloud_cover_percent") is None,
            item.get("cloud_cover_percent") if item.get("cloud_cover_percent") is not None else 101,
            item.get("acquired_at", ""),
        )
    )
    if not candidates:
        raise SentinelHubProcessError(
            "No Sentinel-2 L2A scenes intersect the validation AOI."
        )

    failures = []
    for item in candidates[:3]:
        try:
            acquired = datetime.fromisoformat(
                str(item.get("acquired_at", "")).replace("Z", "+00:00")
            )
            time_from = (acquired - timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
            time_to = (acquired + timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
            result = fetch_sentinel2_surface_indicators(
                AOI,
                time_from,
                time_to,
                cloud_cover_max=80,
                resolution_m=20,
                minimum_valid_pixels=25,
            )
        except (SentinelHubProcessError, ValueError) as exc:
            failures.append({
                "item_id": item.get("item_id"),
                "error_class": type(exc).__name__,
                "error": str(exc),
            })
            continue

        report = {
            "test": "RootPulse live Sentinel-2 L2A parcel-indicator acceptance",
            "provider": "Copernicus Data Space Sentinel Hub Process API",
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

    raise SentinelHubProcessError(
        "No tested Sentinel-2 scene produced sufficient valid AOI pixels. "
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
            "scientific_note": "NDVI and NDMI are surface vegetation indicators, not root-zone moisture or irrigation instructions.",
        }
        REPORT_PATH.write_text(
            json.dumps(failure, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        print(json.dumps(failure, ensure_ascii=False, indent=2), flush=True)
        raise
