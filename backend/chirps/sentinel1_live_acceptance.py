"""Live acceptance of Sentinel-1 GRD terrain-corrected gamma0 backscatter."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from copernicus_stac import search_items
from sentinelhub_process_client import (
    SentinelHubProcessError,
    fetch_sentinel1_terrain_corrected_backscatter,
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
REPORT_PATH = Path(os.getenv("ROOTPULSE_S1_LIVE_REPORT", "sentinel1_live_report.json"))


def run_acceptance() -> dict:
    if not os.getenv("ROOTPULSE_CDSE_CLIENT_ID") or not os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET"):
        raise SentinelHubProcessError(
            "ROOTPULSE_CDSE_CLIENT_ID and ROOTPULSE_CDSE_CLIENT_SECRET are required."
        )
    catalogue = search_items(
        AOI,
        START,
        END,
        collection="sentinel-1-grd",
        limit=20,
    )
    candidates = [
        item for item in catalogue.get("items", [])
        if "IW" in str(item.get("item_id", "")).upper()
        and "DV" in str(item.get("item_id", "")).upper()
    ]
    candidates.sort(key=lambda item: item.get("acquired_at", ""), reverse=True)
    if not candidates:
        raise SentinelHubProcessError(
            "No dual-polarization Sentinel-1 IW GRD scene was found for the validation AOI."
        )

    failures = []
    for item in candidates[:2]:
        try:
            acquired = datetime.fromisoformat(
                str(item.get("acquired_at", "")).replace("Z", "+00:00")
            )
            time_from = (acquired - timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
            time_to = (acquired + timedelta(seconds=60)).isoformat().replace("+00:00", "Z")
            result = fetch_sentinel1_terrain_corrected_backscatter(
                AOI,
                time_from,
                time_to,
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
            "test": "RootPulse live Sentinel-1 GRD terrain-corrected backscatter acceptance",
            "provider": "Copernicus Data Space Sentinel Hub Process API",
            "status": "PASSED",
            "collection": "sentinel-1-grd",
            "aoi_type": "synthetic_yemen_validation_polygon_not_a_farm",
            "catalogue_candidates": len(candidates),
            "selected_scene": {
                "item_id": item.get("item_id"),
                "acquired_at": item.get("acquired_at"),
            },
            "processing_result": result,
            "scientific_guardrails": {
                "backscatter_is_gamma0_terrain": True,
                "orthorectified_with_copernicus_dem_30m": True,
                "speckle_filter_applied": "LEE_3x3",
                "direct_root_zone_soil_moisture_measurement": False,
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
        "No tested Sentinel-1 scene produced sufficient valid AOI pixels. "
        + json.dumps(failures, ensure_ascii=False)
    )


if __name__ == "__main__":
    try:
        result = run_acceptance()
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), flush=True)
    except Exception as exc:
        failure = {
            "test": "RootPulse live Sentinel-1 GRD terrain-corrected backscatter acceptance",
            "status": "FAILED",
            "error_class": type(exc).__name__,
            "error": str(exc),
            "scientific_note": "Sentinel-1 gamma0 backscatter is influenced by surface moisture, vegetation, roughness and acquisition geometry; it is not direct volumetric or root-zone soil moisture.",
        }
        REPORT_PATH.write_text(
            json.dumps(failure, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        print(json.dumps(failure, ensure_ascii=False, indent=2), flush=True)
        raise
