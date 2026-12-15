"""Opt-in live CDSE smoke test for one small Sentinel-2 L2A AOI.

This is an integration check, not a production benchmark or field validation.
Credentials are read only from environment variables and are never printed.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from copernicus_stac import search_items
from sentinel2_pipeline import has_required_sentinel2_assets, process_sentinel2_item


DEFAULT_AOI = {
    "type": "Polygon",
    "coordinates": [[
        [48.0000, 15.0000],
        [48.0100, 15.0000],
        [48.0100, 15.0100],
        [48.0000, 15.0100],
        [48.0000, 15.0000],
    ]],
}


def main() -> int:
    report = {
        "test": "sentinel2_cdse_live_smoke",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "provider": "Copernicus Data Space Ecosystem",
        "status": "FAILED",
        "credential_mode": "configured" if os.getenv("CDSE_USERNAME") and os.getenv("CDSE_PASSWORD") else "anonymous",
    }
    try:
        raw_aoi = os.getenv("ROOTPULSE_S2_SMOKE_AOI_GEOJSON", "").strip()
        aoi = json.loads(raw_aoi) if raw_aoi else DEFAULT_AOI
        start = os.getenv("ROOTPULSE_S2_SMOKE_START", "2026-11-01T00:00:00Z")
        end = os.getenv("ROOTPULSE_S2_SMOKE_END", "2026-12-15T23:59:59Z")
        cloud_max = float(os.getenv("ROOTPULSE_S2_SMOKE_CLOUD_MAX", "40"))
        minimum_pixels = int(os.getenv("ROOTPULSE_S2_SMOKE_MIN_PIXELS", "25"))

        catalogue = search_items(
            geometry=aoi,
            start_datetime=start,
            end_datetime=end,
            collection="sentinel-2-l2a",
            limit=50,
            cloud_cover_max=cloud_max,
        )
        candidates = [
            item for item in catalogue["items"]
            if has_required_sentinel2_assets(item)
            and item.get("cloud_cover_percent") is not None
        ]
        report.update({
            "catalogue_items_found": catalogue["returned_items"],
            "processable_candidates": len(candidates),
            "date_range": {"start": start, "end": end},
            "scene_cloud_cover_max_percent": cloud_max,
        })
        if not candidates:
            raise RuntimeError("No matching live STAC item with B04, B08, B11 and SCL assets was found.")

        candidates.sort(key=lambda item: (item["cloud_cover_percent"], item["acquired_at"]))
        best_cloud = candidates[0]["cloud_cover_percent"]
        selected = max(
            (item for item in candidates if item["cloud_cover_percent"] == best_cloud),
            key=lambda item: item["acquired_at"],
        )
        report["selected_scene"] = {
            "item_id": selected.get("item_id"),
            "acquired_at": selected.get("acquired_at"),
            "cloud_cover_percent": selected.get("cloud_cover_percent"),
            "asset_keys": selected.get("asset_keys"),
            "asset_hosts": sorted({
                urlparse(asset.get("href", "")).hostname or ""
                for asset in selected.get("assets", {}).values()
                if isinstance(asset, dict)
            }),
            "metadata_assets": {
                key: {
                    "type": selected.get("assets", {}).get(key, {}).get("type")
                    if isinstance(selected.get("assets", {}).get(key), dict) else None,
                    "title": selected.get("assets", {}).get(key, {}).get("title")
                    if isinstance(selected.get("assets", {}).get(key), dict) else None,
                    "href_scheme": urlparse(
                        selected.get("assets", {}).get(key, {}).get("href", "")
                    ).scheme if isinstance(selected.get("assets", {}).get(key), dict) else None,
                    "href_path_suffix": Path(urlparse(
                        selected.get("assets", {}).get(key, {}).get("href", "")
                    ).path).suffix if isinstance(selected.get("assets", {}).get(key), dict) else None,
                    "alternate_access_methods": sorted(
                        (selected.get("assets", {}).get(key, {}).get("alternate") or {}).keys()
                    ) if isinstance(selected.get("assets", {}).get(key), dict) else [],
                }
                for key in ("product_metadata", "granule_metadata", "Product")
            },
            "reflectance_metadata": {
                key: {
                    "asset_key": next((
                        alias for alias in aliases
                        if isinstance(selected.get("assets", {}).get(alias), dict)
                    ), None),
                    "raster_bands": next((
                        selected["assets"][alias].get("raster:bands")
                        for alias in aliases
                        if isinstance(selected.get("assets", {}).get(alias), dict)
                    ), None),
                    "eo_bands": next((
                        selected["assets"][alias].get("eo:bands")
                        for alias in aliases
                        if isinstance(selected.get("assets", {}).get(alias), dict)
                    ), None),
                    "alternate_access_methods": next((
                        sorted((selected["assets"][alias].get("alternate") or {}).keys())
                        for alias in aliases
                        if isinstance(selected.get("assets", {}).get(alias), dict)
                    ), []),
                }
                for key, aliases in {
                    "B04": ("B04", "B04_10m", "red"),
                    "B08": ("B08", "B08_10m", "nir"),
                    "B11": ("B11", "B11_20m", "swir16"),
                    "SCL": ("SCL", "SCL_20m", "scl"),
                }.items()
            },
        }

        result = process_sentinel2_item(
            selected,
            aoi,
            minimum_valid_pixels=minimum_pixels,
        )
        report["processing_result"] = result
        if result.get("status") != "USABLE_SURFACE_INDICATORS":
            raise RuntimeError(
                "The selected live scene was downloaded but did not pass pixel-quality acceptance."
            )
        report["status"] = "PASSED"
    except Exception as exc:
        # Keep the report useful without leaking credentials, tokens or signed URLs.
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)[:1000]
    finally:
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        output = Path(os.getenv("ROOTPULSE_S2_SMOKE_REPORT", "sentinel2_live_report.json"))
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    return 0 if report["status"] == "PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
