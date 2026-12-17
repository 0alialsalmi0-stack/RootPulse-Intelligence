"""Test a published FTW Cambodia field polygon against live FAO WaPOR."""
from __future__ import annotations

import hashlib
import heapq
import json
import math
from pathlib import Path
import tempfile
from urllib.parse import urlparse

import requests
from rasterio.warp import transform_geom
from shapely import wkb
from shapely.geometry import mapping, shape

from wapor_v3_client import WaPORClientError, WaPORV3Client
from wapor_polygon_live_acceptance import _independent_rasterio_summary

SOURCE_URL = "https://data.source.coop/kerner-lab/fields-of-the-world-cambodia/boundaries_cambodia_2021.parquet"
SOURCE_ID = "fields-of-the-world-cambodia-2021"
SOURCE_LICENSE = "CC-BY-4.0"
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024
MAX_CANDIDATES = 12
MAPSETS = ("L2-RSM-D", "L1-RSM-D")


def _parse_polygon_wkb(raw):
    if isinstance(raw, memoryview):
        raw = raw.tobytes()
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("Geometry must be binary WKB.")
    geometry = wkb.loads(bytes(raw))
    if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Geometry must be Polygon or MultiPolygon.")
    if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
        raise ValueError("Geometry is empty, invalid, or has zero area.")
    return geometry


def _is_cambodia_bbox(bounds):
    min_x, min_y, max_x, max_y = bounds
    return (
        100 <= min_x <= 110 and 100 <= max_x <= 110
        and 8 <= min_y <= 16 and 8 <= max_y <= 16
    )


def _download_source(path):
    parsed = urlparse(SOURCE_URL)
    if parsed.scheme != "https" or parsed.hostname != "data.source.coop":
        raise ValueError("FTW source URL is not allow-listed.")
    digest = hashlib.sha256()
    total = 0
    try:
        with requests.get(SOURCE_URL, stream=True, timeout=(15, 90)) as response:
            response.raise_for_status()
            declared = response.headers.get("Content-Length")
            if declared and int(declared) > MAX_DOWNLOAD_BYTES:
                raise ValueError("FTW download exceeds configured size limit.")
            with path.open("wb") as output:
                for chunk in response.iter_content(1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ValueError("FTW download exceeds configured size limit.")
                    digest.update(chunk)
                    output.write(chunk)
    except requests.RequestException as exc:
        raise RuntimeError("Unable to download the public FTW dataset.") from exc
    if total == 0:
        raise ValueError("FTW source download is empty.")
    return {
        "url": SOURCE_URL,
        "source_id": SOURCE_ID,
        "license": SOURCE_LICENSE,
        "documented_crs": "EPSG:4326",
        "download_bytes": total,
        "sha256": digest.hexdigest(),
    }


def _largest_field_candidates(parquet_path, limit=MAX_CANDIDATES):
    import pyarrow.parquet as pq

    parquet = pq.ParquetFile(parquet_path)
    columns = parquet.schema_arrow.names
    if "geometry" not in columns:
        raise ValueError("FTW GeoParquet has no geometry column.")
    id_column = "id" if "id" in columns else None
    selected = [column for column in (id_column, "geometry") if column]
    heap = []
    sequence = 0
    scanned = 0
    valid = 0
    for batch in parquet.iter_batches(batch_size=4096, columns=selected):
        for record in batch.to_pylist():
            scanned += 1
            try:
                geom = _parse_polygon_wkb(record["geometry"])
                if not _is_cambodia_bbox(geom.bounds):
                    continue
                projected = shape(transform_geom(
                    "EPSG:4326", "EPSG:32648", mapping(geom), precision=7
                ))
                area_m2 = float(projected.area)
                if not math.isfinite(area_m2) or not 0 < area_m2 < 100_000_000:
                    continue
                valid += 1
                candidate = {
                    "field_id": str(record.get(id_column)) if id_column else f"row-{scanned}",
                    "area_m2": area_m2,
                    "area_hectares": area_m2 / 10_000,
                    "geometry": mapping(geom),
                    "bbox_wgs84": list(geom.bounds),
                }
                item = (area_m2, sequence, candidate)
                sequence += 1
                if len(heap) < limit:
                    heapq.heappush(heap, item)
                elif area_m2 > heap[0][0]:
                    heapq.heapreplace(heap, item)
            except (TypeError, ValueError, KeyError):
                continue
    candidates = [item[2] for item in sorted(heap, key=lambda item: item[0], reverse=True)]
    if not candidates:
        raise ValueError("No valid Cambodia field polygons found in FTW dataset.")
    return candidates, {
        "rows_scanned": scanned,
        "valid_cambodia_polygon_rows": valid,
        "candidate_count": len(candidates),
        "area_ranking_crs": "EPSG:32648",
    }


def _latest_dated_raster(client, mapset_code):
    rasters = client.list_rasters(mapset_code)
    dated = []
    for raster in rasters:
        dimensions = raster.metadata.get("dimensions")
        if not isinstance(dimensions, list):
            continue
        time_dim = next((
            item for item in dimensions
            if isinstance(item, dict) and item.get("type") == "TIME"
        ), None)
        member = time_dim.get("member") if isinstance(time_dim, dict) else None
        if isinstance(member, dict) and member.get("startDate") and member.get("endDate"):
            dated.append((str(member["endDate"]), raster))
    if not dated:
        raise RuntimeError(f"No explicitly dated raster found for {mapset_code}.")
    return max(dated, key=lambda pair: (pair[0], pair[1].raster_code))[1]


def _independent_comparison(primary, independent):
    stats = {}
    for key in ("mean", "median", "minimum", "maximum"):
        a, b = primary["statistics"][key], independent["statistics"][key]
        stats[key] = {
            "client": a,
            "independent_rasterio": b,
            "matches": math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-9),
        }
    checks = {
        "statistics_match": all(value["matches"] for value in stats.values()),
        "pixel_counts_match": (
            primary["valid_pixel_count"] == independent["valid_pixel_count"]
            and primary["pixels_inside_polygon"] == independent["pixels_inside_polygon"]
        ),
        "unit_matches": primary["unit"] == independent["unit"],
        "scale_matches": math.isclose(primary["scale_factor"], independent["scale_factor"], rel_tol=0, abs_tol=1e-12),
        "offset_matches": math.isclose(primary["scale_offset"], independent["scale_offset"], rel_tol=0, abs_tol=1e-12),
        "coverage_matches": math.isclose(primary["geometry_coverage_fraction"], independent["geometry_coverage_fraction"], rel_tol=1e-7, abs_tol=1e-9),
    }
    return {"statistics": stats, "checks": checks, "all_match": all(checks.values())}


def main():
    output = Path(".")
    report_path = output / "ftw_wapor_live_report.json"
    geometry_path = output / "ftw_selected_field.geojson"
    report = {
        "test": "Public FTW field polygon against live FAO WaPOR",
        "status": "EXECUTION_ERROR",
        "source": {
            "source_id": SOURCE_ID,
            "url": SOURCE_URL,
            "license": SOURCE_LICENSE,
            "documented_crs": "EPSG:4326",
            "field_observation_date": "2021-08",
        },
        "attempted_mapsets": list(MAPSETS),
        "not_a_farmer_record": True,
        "not_ownership_evidence": True,
        "operational_recommendation_allowed": False,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="rootpulse-ftw-") as directory:
            parquet_path = Path(directory) / "fields.parquet"
            source_meta = _download_source(parquet_path)
            candidates, scan = _largest_field_candidates(parquet_path)
            report["source"].update(source_meta)
            report["dataset_scan"] = scan
            report["candidate_fields"] = [
                {
                    "field_id": item["field_id"],
                    "area_hectares": item["area_hectares"],
                    "bbox_wgs84": item["bbox_wgs84"],
                } for item in candidates
            ]
            client = WaPORV3Client(timeout_seconds=35, max_pages=30)
            attempts = []
            accepted = None
            for mapset in MAPSETS:
                try:
                    raster = _latest_dated_raster(client, mapset)
                except WaPORClientError as exc:
                    attempts.append({"mapset": mapset, "status": "MAPSET_UNAVAILABLE", "error": str(exc)[:500]})
                    continue
                for candidate in candidates:
                    try:
                        result = client.summarize_polygon(mapset, candidate["geometry"], raster.raster_code)
                        attempt = {
                            "mapset": mapset,
                            "raster_code": raster.raster_code,
                            "field_id": candidate["field_id"],
                            "field_area_hectares": candidate["area_hectares"],
                            "quality_status": result["quality_status"],
                            "valid_pixel_count": result["valid_pixel_count"],
                            "pixels_inside_polygon": result["pixels_inside_polygon"],
                            "valid_pixel_fraction": result["valid_pixel_fraction"],
                            "geometry_coverage_fraction": result["geometry_coverage_fraction"],
                        }
                        attempts.append(attempt)
                        if result["quality_status"] != "SPATIAL_SUPPORT_AVAILABLE" or not result.get("temporal_support"):
                            continue
                        independent = _independent_rasterio_summary(raster, candidate["geometry"])
                        comparison = _independent_comparison(result, independent)
                        if not comparison["all_match"]:
                            raise AssertionError("WaPOR client and independent Rasterio results disagree.")
                        accepted = (candidate, raster, result, comparison)
                        break
                    except (WaPORClientError, ValueError) as exc:
                        attempts.append({
                            "mapset": mapset,
                            "raster_code": raster.raster_code,
                            "field_id": candidate["field_id"],
                            "status": "FIELD_OR_RASTER_UNAVAILABLE",
                            "error": str(exc)[:500],
                        })
                if accepted:
                    break
            report["attempts"] = attempts
            if accepted:
                candidate, raster, result, comparison = accepted
                geometry_path.write_text(json.dumps({
                    "type": "FeatureCollection",
                    "name": "FTW public field test polygon",
                    "features": [{
                        "type": "Feature",
                        "id": candidate["field_id"],
                        "properties": {
                            "source": SOURCE_ID,
                            "license": SOURCE_LICENSE,
                            "field_area_hectares": candidate["area_hectares"],
                            "observation_date": "2021-08",
                            "test_only": True,
                        },
                        "geometry": candidate["geometry"],
                    }],
                }, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
                report.update({
                    "status": "PASSED",
                    "selected_field": {
                        "field_id": candidate["field_id"],
                        "area_hectares": candidate["area_hectares"],
                        "bbox_wgs84": candidate["bbox_wgs84"],
                        "geojson_artifact": geometry_path.name,
                    },
                    "wapor_selection": {
                        "mapset": raster.mapset_code,
                        "raster_code": raster.raster_code,
                        "temporal_support": result["temporal_support"],
                        "unit": result["unit"],
                        "measure_caption": result.get("measure_caption"),
                        "scale_factor": result["scale_factor"],
                        "scale_offset": result["scale_offset"],
                    },
                    "zonal_result": {
                        "statistics": result["statistics"],
                        "valid_pixel_count": result["valid_pixel_count"],
                        "pixels_inside_polygon": result["pixels_inside_polygon"],
                        "valid_pixel_fraction": result["valid_pixel_fraction"],
                        "geometry_coverage_fraction": result["geometry_coverage_fraction"],
                        "quality_status": result["quality_status"],
                    },
                    "independent_rasterio_comparison": comparison,
                })
            else:
                report["status"] = "NO_FIELD_WITH_ADEQUATE_WAPOR_SUPPORT"
                report["interpretation"] = (
                    "The public fields were read, but none of the largest tested polygons "
                    "met the current WaPOR spatial-support threshold. This is a valid "
                    "negative result; do not weaken the threshold."
                )
    except Exception as exc:
        report["status"] = "EXECUTION_ERROR"
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)[:1000]

    report["scientific_limitations"] = [
        "The source polygon is a research benchmark boundary, not a farmer record or ownership evidence.",
        "WaPOR relative soil moisture is not direct volumetric root-zone moisture.",
        "Remote-sensing estimates are not field measurements.",
        "This test does not authorize irrigation recommendations.",
    ]
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["status"] == "EXECUTION_ERROR" else 0


if __name__ == "__main__":
    raise SystemExit(main())
