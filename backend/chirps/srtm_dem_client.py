"""NASA LP DAAC SRTMGL1 V003 tile discovery and authenticated download.

CMR discovery is public. Protected LP DAAC tile downloads use the existing
ROOTPULSE_EARTHDATA_TOKEN secret at runtime. No credential is accepted from a
farmer request, logged, or persisted. Only the official LP DAAC host is allowed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import zipfile

import requests

CMR_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
SHORT_NAME = "SRTMGL1"
VERSION = "003"
ALLOWED_DOWNLOAD_HOSTS = {"data.lpdaac.earthdatacloud.nasa.gov"}
MAX_GRANULES = 25
MAX_COMPRESSED_BYTES = 200 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 150 * 1024 * 1024
TILE_PATTERN = re.compile(r"^[NS]\d{2}[EW]\d{3}\.SRTMGL1\.hgt\.zip$", re.IGNORECASE)


class SrtmDownloadError(RuntimeError):
    """Raised when NASA SRTM discovery, authentication or tile validation fails."""


def _validate_bbox(bbox):
    if not isinstance(bbox, (tuple, list)) or len(bbox) != 4:
        raise SrtmDownloadError("bbox must be (west, south, east, north) in WGS84.")
    try:
        west, south, east, north = map(float, bbox)
    except (TypeError, ValueError) as exc:
        raise SrtmDownloadError("bbox coordinates must be numeric.") from exc
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise SrtmDownloadError("bbox is outside WGS84 bounds or has zero area.")
    if (east - west) * (north - south) > 25:
        raise SrtmDownloadError("Requested SRTM bbox is too large; request a smaller catchment extent.")
    return west, south, east, north


def _download_url(entry):
    links = list(entry.get("links", []))
    # CMR legacy JSON and UMM projections expose downloadable URLs under
    # OnlineAccessURLs; normalize those records to the same link contract.
    for item in entry.get("OnlineAccessURLs", []):
        if isinstance(item, dict):
            links.append({"href": item.get("URL"), "rel": "data"})
    for link in links:
        href = link.get("href")
        rel = str(link.get("rel", "")).lower()
        if not href or "data" not in rel:
            continue
        from urllib.parse import urlparse
        parsed = urlparse(href)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS:
            continue
        filename = parsed.path.rsplit("/", 1)[-1]
        if TILE_PATTERN.fullmatch(filename):
            return href, filename
    return None, None


def discover_srtm_tiles(bbox, *, session=None):
    """Discover exact SRTMGL1 V003 granules intersecting a WGS84 bounding box."""
    west, south, east, north = _validate_bbox(bbox)
    client = session or requests.Session()
    response = client.get(
        CMR_URL,
        params={
            "short_name": SHORT_NAME,
            "version": VERSION,
            "bounding_box": f"{west},{south},{east},{north}",
            "page_size": MAX_GRANULES + 1,
        },
        headers={"Accept": "application/json"},
        timeout=(10, 45),
    )
    if response.status_code != 200:
        raise SrtmDownloadError(f"CMR discovery failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
        entries = payload["feed"]["entry"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SrtmDownloadError("CMR returned an invalid granule response.") from exc
    if len(entries) > MAX_GRANULES:
        raise SrtmDownloadError("Requested bbox intersects too many SRTM tiles; split the request.")
    tiles = []
    for entry in entries:
        url, filename = _download_url(entry)
        if url:
            tiles.append({
                "granule_id": entry.get("id"),
                "filename": filename,
                "url": url,
                "provider": "NASA_LP_DAAC",
                "product": "SRTMGL1.003",
            })
    if not tiles:
        raise SrtmDownloadError("CMR found no downloadable SRTMGL1 V003 tiles for the requested bbox.")
    return tiles


def build_projected_dem_mosaic(tile_paths, output_path, *, target_crs, resolution_m=30.0,
                               clip_bbox_wgs84=None):
    """Mosaic downloaded HGT/GeoTIFF tiles and reproject to a metric CRS."""
    import math
    import numpy as np
    import rasterio
    from rasterio.merge import merge
    from rasterio.windows import from_bounds, transform as window_transform
    from rasterio.warp import Resampling, calculate_default_transform, reproject
    from rasterio.crs import CRS

    if not isinstance(tile_paths, (list, tuple)) or not tile_paths:
        raise SrtmDownloadError("tile_paths must contain at least one local raster.")
    try:
        crs = CRS.from_user_input(target_crs)
    except Exception as exc:
        raise SrtmDownloadError("target_crs is invalid.") from exc
    if crs.is_geographic:
        raise SrtmDownloadError("target_crs must be projected with linear units.")
    try:
        unit_name, factor = crs.linear_units_factor
        factor = float(factor)
    except (AttributeError, TypeError, ValueError) as exc:
        raise SrtmDownloadError("target_crs linear units cannot be converted to metres.") from exc
    if not unit_name or not math.isfinite(factor) or factor <= 0:
        raise SrtmDownloadError("target_crs linear units cannot be converted to metres.")
    if isinstance(resolution_m, bool) or not math.isfinite(float(resolution_m)) or resolution_m <= 0:
        raise SrtmDownloadError("resolution_m must be positive and finite.")
    datasets = []
    try:
        for path in tile_paths:
            datasets.append(rasterio.open(path))
        if any(ds.crs is None for ds in datasets):
            raise SrtmDownloadError("Every DEM tile must have a declared CRS.")
        if len({ds.crs for ds in datasets}) != 1:
            raise SrtmDownloadError("DEM tiles must share one source CRS before mosaicking.")
        if any((ds.units and ds.units[0] not in {"m", "metre", "meter"}) for ds in datasets):
            raise SrtmDownloadError("DEM elevation units must be metres.")
        mosaic, source_transform = merge(datasets, nodata=-32768)
        source_crs = datasets[0].crs
        if clip_bbox_wgs84 is not None:
            west, south, east, north = _validate_bbox(clip_bbox_wgs84)
            if source_crs.to_epsg() != 4326:
                from rasterio.warp import transform_bounds
                west, south, east, north = transform_bounds(
                    "EPSG:4326", source_crs, west, south, east, north, densify_pts=21
                )
            window = from_bounds(west, south, east, north, source_transform)
            window = window.round_offsets().round_lengths()
            if window.width <= 0 or window.height <= 0:
                raise SrtmDownloadError("Clip bbox does not intersect the downloaded DEM tiles.")
            mosaic = mosaic[:, int(window.row_off):int(window.row_off + window.height),
                            int(window.col_off):int(window.col_off + window.width)]
            source_transform = window_transform(window, source_transform)
            if mosaic.size == 0:
                raise SrtmDownloadError("Clipped DEM mosaic is empty.")
        left, bottom, right, top = rasterio.transform.array_bounds(
            mosaic.shape[1], mosaic.shape[2], source_transform
        )
        resolution_units = float(resolution_m) / factor
        target_transform, width, height = calculate_default_transform(
            source_crs, crs, mosaic.shape[2], mosaic.shape[1],
            left, bottom, right, top, resolution=resolution_units,
        )
        if width <= 0 or height <= 0 or width * height > 20_000_000:
            raise SrtmDownloadError("Projected DEM mosaic exceeds the 20-million-cell safety limit.")
        destination = np.full((1, height, width), -32768, dtype=np.int16)
        reproject(
            source=mosaic[0].astype(np.int16, copy=False),
            destination=destination[0],
            src_transform=source_transform,
            src_crs=source_crs,
            src_nodata=-32768,
            dst_transform=target_transform,
            dst_crs=crs,
            dst_nodata=-32768,
            resampling=Resampling.bilinear,
        )
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(
            output, "w", driver="GTiff", height=height, width=width, count=1,
            dtype="int16", crs=crs, transform=target_transform, nodata=-32768,
            compress="deflate", tiled=True,
        ) as dst:
            dst.write(destination)
            dst.set_band_unit(1, "m")
            dst.update_tags(
                source_id="nasa_srtm_gl1_v003",
                product="SRTMGL1.003",
                vertical_datum="EGM96 geoid",
                resampling="bilinear",
                target_resolution_m=str(resolution_m),
                evidence_class="REMOTE_SENSING_ESTIMATE",
            )
        return {
            "path": str(output),
            "crs": crs.to_string(),
            "width": width,
            "height": height,
            "pixel_size_m": float(resolution_m),
            "vertical_unit": "m",
            "vertical_datum": "EGM96 geoid",
            "nodata": -32768,
            "evidence_class": "REMOTE_SENSING_ESTIMATE",
        }
    except SrtmDownloadError:
        raise
    except Exception as exc:
        raise SrtmDownloadError(f"Unable to mosaic/reproject SRTM tiles: {exc}") from exc
    finally:
        for dataset in datasets:
            dataset.close()


def download_srtm_tiles(bbox, destination_dir, *, token=None, session=None):
    """Download and safely extract only HGT files from official LP DAAC tiles."""
    bearer = token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(bearer, str) or not bearer.strip():
        raise SrtmDownloadError("ROOTPULSE_EARTHDATA_TOKEN is required for LP DAAC downloads.")
    west, south, east, north = _validate_bbox(bbox)
    tiles = discover_srtm_tiles((west, south, east, north), session=session)
    client = session or requests.Session()
    destination = Path(destination_dir)
    destination.mkdir(parents=True, exist_ok=True)
    outputs = []
    for tile in tiles:
        target = destination / tile["filename"].removesuffix(".zip")
        if target.exists() and target.stat().st_size > 0:
            outputs.append({**tile, "local_path": str(target), "download_status": "CACHED"})
            continue
        response = client.get(
            tile["url"],
            headers={"Authorization": f"Bearer {bearer}", "Accept": "application/zip"},
            stream=True,
            timeout=(15, 180),
        )
        if response.status_code != 200:
            raise SrtmDownloadError(
                f"LP DAAC download failed for {tile['filename']} with HTTP {response.status_code}."
            )
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_COMPRESSED_BYTES:
                raise SrtmDownloadError(f"{tile['filename']} exceeds the compressed size limit.")
            chunks.append(chunk)
        archive_bytes = b"".join(chunks)
        import io
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                members = [m for m in archive.infolist() if m.filename.lower().endswith(".hgt")]
                if len(members) != 1 or members[0].file_size > MAX_UNCOMPRESSED_BYTES:
                    raise SrtmDownloadError(f"{tile['filename']} has an unexpected archive structure.")
                member = members[0]
                if Path(member.filename).name != member.filename:
                    raise SrtmDownloadError("Archive contains an unsafe path.")
                payload = archive.read(member)
        except zipfile.BadZipFile as exc:
            raise SrtmDownloadError(f"{tile['filename']} is not a valid ZIP archive.") from exc
        expected_hgt_bytes = 3601 * 3601 * 2
        if len(payload) != expected_hgt_bytes:
            raise SrtmDownloadError(
                f"{tile['filename']} HGT size is invalid: expected {expected_hgt_bytes} bytes."
            )
        temporary = target.with_suffix(target.suffix + ".part")
        temporary.write_bytes(payload)
        temporary.replace(target)
        outputs.append({**tile, "local_path": str(target), "download_status": "DOWNLOADED"})
    return {
        "source_id": "nasa_srtm_gl1_v003",
        "product": "SRTMGL1.003",
        "citation": "NASA JPL (2013), NASA Shuttle Radar Topography Mission Global 1 arc second, LP DAAC, DOI 10.5067/MEaSUREs/SRTM/SRTMGL1.003",
        "requested_bbox_wgs84": [west, south, east, north],
        "tile_count": len(outputs),
        "tiles": outputs,
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "limitations": [
            "SRTM represents the 2000 mission surface, not a current bare-earth survey.",
            "HGT voids and source-pixel provenance must be checked before hydrologic use.",
            "A mosaic must be reprojected to a suitable local metric CRS before contributing-area calculations.",
        ],
    }
