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
    links = entry.get("links", [])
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


def download_srtm_tiles(bbox, destination_dir, *, token=None, session=None):
    """Download and safely extract only HGT files from official LP DAAC tiles."""
    bearer = token or os.getenv("ROOTPULSE_EARTHDATA_TOKEN")
    if not isinstance(bearer, str) or not bearer.strip():
        raise SrtmDownloadError("ROOTPULSE_EARTHDATA_TOKEN is required for LP DAAC downloads.")
    tiles = discover_srtm_tiles(bbox, session=session)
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
        if not payload:
            raise SrtmDownloadError(f"{tile['filename']} contains an empty HGT raster.")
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
