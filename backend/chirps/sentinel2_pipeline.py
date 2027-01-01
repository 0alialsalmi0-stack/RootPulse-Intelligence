"""Download and quality-gate one Sentinel-2 L2A GeoTIFF/JPEG2000 scene for a user-supplied AOI.

This module deliberately fails closed: it requires calibrated surface-reflectance
scale metadata, co-registers 20 m inputs to the B08 10 m grid, applies SCL
quality screening, and returns parcel-level summaries only. It never interprets
NDVI/NDMI as root-zone soil moisture or emits irrigation instructions.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import numpy as np
import rasterio
import requests

from provider_resilience import request_with_retries
from copernicus_swi_client import CopernicusSwiError, _get_access_token as get_cdse_client_token
from rasterio.enums import Resampling
from rasterio.mask import mask
from rasterio.windows import Window
from rasterio.features import geometry_window
from rasterio.features import geometry_mask
from sentinel2_spatial_subregions import summarize_equal_grid_subregions
from rasterio.errors import WindowError
from rasterio.warp import reproject, transform_geom
from shapely.geometry import shape, mapping


CONNECT_TIMEOUT_SECONDS = 15
READ_TIMEOUT_SECONDS = 120
MAX_ASSET_BYTES = 512 * 1024 * 1024
MAX_TOTAL_ASSET_BYTES = 1024 * 1024 * 1024
MAX_AOI_PIXELS = 4_000_000
MAX_REDIRECTS = 4
REQUIRED_ASSETS = ("B04", "B08", "B11", "SCL")
ALLOWED_HOST_SUFFIXES = (
    ".dataspace.copernicus.eu",
    ".cloudferro.com",
)


class Sentinel2ProcessingError(RuntimeError):
    """Raised when a Sentinel-2 asset cannot safely be processed."""


def _safe_asset_url(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Sentinel2ProcessingError("Sentinel-2 asset has no download URL.")
    parsed = urlparse(value.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise Sentinel2ProcessingError("Only HTTPS Sentinel-2 asset URLs are allowed.")
    if not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in ALLOWED_HOST_SUFFIXES):
        raise Sentinel2ProcessingError("Sentinel-2 asset host is not an approved Copernicus/CDSE host.")
    if parsed.username or parsed.password:
        raise Sentinel2ProcessingError("Credentials embedded in asset URLs are not allowed.")
    return value.strip()


def _get_access_token(session: requests.Session) -> str | None:
    client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
    client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
    if client_id or client_secret:
        if not client_id or not client_secret:
            raise Sentinel2ProcessingError(
                "Both ROOTPULSE_CDSE_CLIENT_ID and ROOTPULSE_CDSE_CLIENT_SECRET must be configured together."
            )
        try:
            return get_cdse_client_token(session, client_id, client_secret)
        except CopernicusSwiError as exc:
            raise Sentinel2ProcessingError(
                "Copernicus client-credentials authentication failed."
            ) from exc

    username = os.getenv("CDSE_USERNAME", "").strip()
    password = os.getenv("CDSE_PASSWORD", "")
    if not username and not password:
        return None
    if not username or not password:
        raise Sentinel2ProcessingError(
            "Both CDSE_USERNAME and CDSE_PASSWORD must be configured together."
        )
    token_url = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    try:
        response = request_with_retries(
            session, "post", token_url, max_attempts=3,
            base_delay_seconds=0.5, max_delay_seconds=4.0,
            data={
                "client_id": "cdse-public",
                "grant_type": "password",
                "username": username,
                "password": password,
            },
            headers={"Accept": "application/json"},
            timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
        )
        response.raise_for_status()
        token = response.json().get("access_token")
    except (requests.RequestException, ValueError, AttributeError) as exc:
        raise Sentinel2ProcessingError(
            "Copernicus authentication failed; check server-side credentials."
        ) from exc
    if not isinstance(token, str) or not token:
        raise Sentinel2ProcessingError(
            "Copernicus authentication response did not contain an access token."
        )
    return token
def _download_asset(url: str, destination: Path, token: str | None, session: requests.Session) -> int:
    current_url = _safe_asset_url(url)
    auth_host = (urlparse(current_url).hostname or '').lower()
    base_headers = {'User-Agent': 'RootPulse-Intelligence/0.3', 'Accept': 'image/tiff,application/octet-stream,*/*'}
    for _ in range(MAX_REDIRECTS + 1):
        headers = dict(base_headers)
        if token and (urlparse(current_url).hostname or '').lower() == auth_host:
            headers['Authorization'] = f'Bearer {token}'
        try:
            response = request_with_retries(session, 'get', current_url, max_attempts=3, base_delay_seconds=0.5, max_delay_seconds=4.0, headers=headers, stream=True, timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS), allow_redirects=False)
        except requests.RequestException as exc:
            host = (urlparse(current_url).hostname or 'unknown').lower()
            raise Sentinel2ProcessingError(f'Sentinel-2 asset transport failed at {host}: {type(exc).__name__}.') from exc
        try:
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get('Location')
                if not location:
                    raise Sentinel2ProcessingError('Asset redirect did not include a Location header.')
                current_url = _safe_asset_url(urljoin(current_url, location))
                continue
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                status = response.status_code
                host = (urlparse(current_url).hostname or 'unknown').lower()
                raise Sentinel2ProcessingError(f'Sentinel-2 asset HTTP request failed with status {status} at {host}.') from exc
            declared_length = response.headers.get('Content-Length')
            if declared_length:
                try:
                    if int(declared_length) > MAX_ASSET_BYTES:
                        raise Sentinel2ProcessingError('Sentinel-2 asset exceeds the configured download size limit.')
                except ValueError as exc:
                    raise Sentinel2ProcessingError('Asset returned an invalid Content-Length.') from exc
            total = 0
            with destination.open('wb') as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_ASSET_BYTES:
                        raise Sentinel2ProcessingError('Sentinel-2 asset exceeded the configured download size limit.')
                    output.write(chunk)
            if total == 0:
                raise Sentinel2ProcessingError('Sentinel-2 asset download was empty.')
            return total
        except requests.RequestException as exc:
            host = (urlparse(current_url).hostname or 'unknown').lower()
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is None:
                status = getattr(response, "status_code", None)
            raise Sentinel2ProcessingError(
                f"Sentinel-2 asset download failed with status {status or 'transport'} at {host}."
            ) from exc
        finally:
            response.close()
    raise Sentinel2ProcessingError('Sentinel-2 asset exceeded the redirect limit.')

def _asset_record(item: dict, key: str) -> dict:
    assets = item.get("assets")
    if not isinstance(assets, dict):
        raise Sentinel2ProcessingError("STAC item does not include asset metadata.")
    aliases = {
        "B04": ("B04", "B04_10m", "red"),
        "B08": ("B08", "B08_10m", "nir"),
        "B11": ("B11", "B11_20m", "swir16"),
        "SCL": ("SCL", "SCL_20m", "scl"),
    }
    for candidate in aliases.get(key, (key,)):
        asset = assets.get(candidate)
        if not isinstance(asset, dict):
            continue
        primary_href = asset.get("href")
        if isinstance(primary_href, str):
            try:
                _safe_asset_url(primary_href)
                return asset
            except Sentinel2ProcessingError:
                pass

        # CDSE's current STAC catalogue can expose the primary object as an
        # s3:// URI and publish HTTPS access paths under the STAC alternate
        # asset extension. Prefer documented HTTPS alternatives while
        # retaining the primary asset's raster metadata (scale/bands).
        alternates = asset.get("alternate")
        if isinstance(alternates, dict):
            preferred = sorted(
                alternates.items(),
                key=lambda pair: (0 if str(pair[0]).lower() in {"odata", "https"} else 1, str(pair[0])),
            )
            for _, alternate in preferred:
                if not isinstance(alternate, dict):
                    continue
                alternate_href = alternate.get("href")
                if not isinstance(alternate_href, str):
                    continue
                try:
                    _safe_asset_url(alternate_href)
                except Sentinel2ProcessingError:
                    continue
                return {**asset, **alternate, "href": alternate_href}
    raise Sentinel2ProcessingError(f"Required Sentinel-2 asset {key} is missing or has no approved HTTPS access path in this STAC item.")


def has_required_sentinel2_assets(item: dict) -> bool:
    """Return whether the item has all required band assets on approved hosts."""
    try:
        for key in REQUIRED_ASSETS:
            _asset_record(item, key)
        return True
    except Sentinel2ProcessingError:
        return False


def _asset_href(item: dict, key: str) -> str:
    return _safe_asset_url(_asset_record(item, key)["href"])



_S2_BAND_IDS = {"B04": 3, "B08": 7, "B11": 11}

def parse_l2a_reflectance_calibration(xml_content: bytes | str) -> dict:
    """Parse authoritative BOA scale/offset values from MTD_MSIL2A.xml."""
    try:
        root = ET.fromstring(xml_content)
    except (ET.ParseError, TypeError, ValueError) as exc:
        raise Sentinel2ProcessingError("Sentinel-2 product calibration XML is malformed.") from exc
    local = lambda tag: tag.rsplit("}", 1)[-1]
    characteristics = next((node for node in root.iter() if local(node.tag) == "Product_Image_Characteristics"), None)
    if characteristics is None:
        raise Sentinel2ProcessingError("Sentinel-2 product metadata lacks Product_Image_Characteristics.")
    quantification = None
    for node in characteristics.iter():
        if local(node.tag) in ("BOA_QUANTIFICATION_VALUE", "QUANTIFICATION_VALUE") and (node.text or "").strip():
            try:
                candidate = float(node.text.strip())
            except ValueError as exc:
                raise Sentinel2ProcessingError("Sentinel-2 BOA quantification value is not numeric.") from exc
            if math.isfinite(candidate) and candidate > 0:
                quantification = candidate
                break
    if quantification is None:
        raise Sentinel2ProcessingError("Sentinel-2 product metadata lacks a valid BOA quantification value.")
    offset_list = next((node for node in characteristics.iter() if local(node.tag) == "BOA_ADD_OFFSET_VALUES_LIST"), None)
    offsets = {}
    if offset_list is not None:
        for node in offset_list.iter():
            if local(node.tag) != "BOA_ADD_OFFSET" or "band_id" not in node.attrib:
                continue
            try:
                band_id = int(node.attrib["band_id"])
                value = float((node.text or "").strip())
            except ValueError as exc:
                raise Sentinel2ProcessingError("Sentinel-2 BOA band offset metadata is malformed.") from exc
            if not math.isfinite(value) or band_id in offsets:
                raise Sentinel2ProcessingError("Sentinel-2 BOA band offset metadata is invalid or duplicated.")
            offsets[band_id] = value
    bands = {}
    for band, band_id in _S2_BAND_IDS.items():
        if band_id not in offsets:
            raise Sentinel2ProcessingError(f"Sentinel-2 product metadata lacks the BOA offset for {band}.")
        bands[band] = {"scale": 1.0 / quantification, "offset": offsets[band_id] / quantification, "offset_dn": offsets[band_id], "band_id": band_id}
    return {"quantification_value": quantification, "bands": bands, "formula": "(DN + BOA_ADD_OFFSET_band) / BOA_QUANTIFICATION_VALUE", "source": "Sentinel-2 L2A MTD_MSIL2A.xml"}

def _download_product_calibration(item: dict, destination: Path, token, session) -> dict:
    try:
        asset = _asset_record(item, "product_metadata")
    except Sentinel2ProcessingError as exc:
        raise Sentinel2ProcessingError("Sentinel-2 item has no accessible product_metadata XML asset.") from exc
    href = asset.get("href")
    if not isinstance(href, str):
        raise Sentinel2ProcessingError("Sentinel-2 product metadata asset has no HTTPS href.")
    _download_asset(href, destination, token, session)
    return parse_l2a_reflectance_calibration(destination.read_bytes())

def _reflectance_scale(
    dataset: rasterio.io.DatasetReader,
    asset: dict | None,
    band_key: str,
    calibration: dict | None = None,
) -> tuple[float, float]:
    scale = None
    offset = None
    band_calibration = calibration.get(band_key) if isinstance(calibration, dict) else None
    if isinstance(band_calibration, dict):
        # Product metadata is the authoritative source for L2A BOA calibration.
        scale = band_calibration.get("scale")
        offset = band_calibration.get("offset")
    if scale is None and isinstance(asset, dict):
        bands = asset.get("raster:bands")
        if isinstance(bands, list) and bands and isinstance(bands[0], dict):
            scale = bands[0].get("scale")
            offset = bands[0].get("offset")

    # Rasterio's default (1, 0) is not evidence that integer DN are
    # already reflectance. Only non-default embedded metadata is accepted.
    if scale is None and dataset.scales and dataset.scales[0] != 1.0:
        scale = dataset.scales[0]
    if offset is None and dataset.offsets and dataset.offsets[0] != 0.0:
        offset = dataset.offsets[0]

    if scale is None:
        raw_config = os.getenv("ROOTPULSE_S2_REFLECTANCE_METADATA_JSON", "").strip()
        if raw_config:
            try:
                config = json.loads(raw_config)
                band_config = config.get(band_key, {})
                scale = band_config.get("scale")
                if offset is None:
                    offset = band_config.get("offset")
            except (ValueError, AttributeError) as exc:
                raise Sentinel2ProcessingError(
                    "ROOTPULSE_S2_REFLECTANCE_METADATA_JSON is invalid."
                ) from exc

    if scale is None:
        # Sentinel-2 source tiles are large. Never read a complete band merely
        # to infer whether reflectance values are already scaled. Integer DN
        # without explicit scale metadata are rejected deterministically;
        # floating-point rasters are sampled through a small bounded window.
        if np.issubdtype(np.dtype(dataset.dtypes[0]), np.integer):
            raise Sentinel2ProcessingError(
                f"{band_key} contains integer reflectance without explicit scale metadata; refusing to guess."
            )
        sample_window = Window(
            0, 0, min(dataset.width, 256), min(dataset.height, 256)
        )
        sample = dataset.read(1, window=sample_window, masked=True)
        if sample.count() and float(np.ma.max(sample)) > 1.5:
            raise Sentinel2ProcessingError(
                f"{band_key} contains unscaled reflectance values without explicit scale metadata; refusing to guess."
            )
        scale = 1.0
    if offset is None:
        offset = 0.0
    scale = float(scale)
    offset = float(offset)
    if not math.isfinite(scale) or scale <= 0 or not math.isfinite(offset):
        raise Sentinel2ProcessingError("Reflectance scale/offset metadata is invalid.")
    return scale, offset


def _read_clipped_band(path: Path, geometry: dict, target_crs=None, target_transform=None,
                       target_shape=None, resampling=Resampling.bilinear, is_scl=False,
                       asset: dict | None = None, band_key: str = "B08",
                       reflectance_calibration: dict | None = None):
    with rasterio.open(path) as source:
        if source.count != 1:
            raise Sentinel2ProcessingError("Each Sentinel-2 band asset must contain exactly one band.")
        if source.crs is None:
            raise Sentinel2ProcessingError("Sentinel-2 band is missing its coordinate reference system.")
        if source.driver not in ("GTiff", "JP2OpenJPEG", "JP2ECW"):
            raise Sentinel2ProcessingError("Sentinel-2 asset must be a supported GeoTIFF or JPEG2000 raster.")
        if target_crs is None and (not source.crs.is_projected or source.crs.linear_units.lower() not in ("metre", "meter")):
            raise Sentinel2ProcessingError("B08 reference grid must use a projected metre-based CRS.")
        if source.width < 1 or source.height < 1:
            raise Sentinel2ProcessingError("Sentinel-2 band has invalid raster dimensions.")
        if is_scl:
            scale, offset = 1.0, 0.0
        else:
            scale, offset = _reflectance_scale(source, asset, band_key, reflectance_calibration)

        if target_crs is None:
            source_geometry = transform_geom("EPSG:4326", source.crs, geometry)
            try:
                window = geometry_window(source, [source_geometry])
                if int(window.width) * int(window.height) > MAX_AOI_PIXELS:
                    raise Sentinel2ProcessingError("AOI exceeds the configured pixel-processing limit.")
                clipped, transform = mask(source, [source_geometry], crop=True, filled=False)
            except WindowError as exc:
                raise Sentinel2ProcessingError("AOI does not overlap the B08 Sentinel-2 raster.") from exc
            except ValueError as exc:
                raise Sentinel2ProcessingError("AOI could not be clipped to the B08 raster.") from exc
            clipped_band = clipped[0]
            if np.issubdtype(np.dtype(source.dtypes[0]), np.integer):
                clipped_band = np.ma.masked_where(clipped_band.data == 0, clipped_band)
            values = np.asarray(clipped_band.astype(np.float32).filled(np.nan), dtype=np.float32)
            values = values * scale + offset
            return values, source.crs, transform

        destination = np.full(target_shape, np.nan, dtype=np.float32)
        # Read only the source pixels intersecting the parcel plus a one-pixel
        # resampling margin. Full Sentinel-2 tiles can exceed the memory budget
        # of a small API instance; never materialize an entire band unnecessarily.
        source_geometry = transform_geom("EPSG:4326", source.crs, geometry)
        try:
            source_window = geometry_window(source, [source_geometry], pad_x=1, pad_y=1)
            source_window = source_window.intersection(
                Window(0, 0, source.width, source.height)
            )
        except (WindowError, ValueError) as exc:
            raise Sentinel2ProcessingError(
                "AOI does not overlap the source Sentinel-2 band."
            ) from exc
        if source_window.width <= 0 or source_window.height <= 0:
            raise Sentinel2ProcessingError(
                "AOI does not overlap the source Sentinel-2 band."
            )
        if int(source_window.width) * int(source_window.height) > MAX_AOI_PIXELS * 4:
            raise Sentinel2ProcessingError(
                "Source AOI window exceeds the configured pixel-processing limit."
            )
        source_data = source.read(1, window=source_window, masked=True)
        if not is_scl and np.issubdtype(np.dtype(source.dtypes[0]), np.integer):
            source_data = np.ma.masked_where(source_data.data == 0, source_data)
        source_array = np.asarray(
            source_data.astype(np.float32).filled(np.nan), dtype=np.float32
        )
        source_nodata = np.nan if source.nodata is None else source.nodata
        reproject(
            source=source_array,
            destination=destination,
            src_transform=source.window_transform(source_window),
            src_crs=source.crs,
            src_nodata=source_nodata,
            dst_transform=target_transform,
            dst_crs=target_crs,
            dst_nodata=np.nan,
            resampling=Resampling.nearest if is_scl else resampling,
        )
        if not is_scl:
            destination = destination * scale + offset
        return destination, source.crs, target_transform


def process_sentinel2_item(
    item: dict,
    aoi_geojson: dict,
    minimum_valid_pixels: int = 25,
    session: requests.Session | None = None,
) -> dict:
    """Download and process B04/B08/B11/SCL for one STAC item and AOI."""
    if not isinstance(item, dict) or item.get("collection") != "sentinel-2-l2a":
        raise ValueError("A Sentinel-2 L2A STAC item is required.")
    if not isinstance(aoi_geojson, dict) or aoi_geojson.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("aoi_geojson must be a GeoJSON Polygon or MultiPolygon.")
    aoi = shape(aoi_geojson)
    if aoi.is_empty or not aoi.is_valid or aoi.area <= 0:
        raise ValueError("AOI must be a valid non-empty polygon.")
    minx, miny, maxx, maxy = aoi.bounds
    if minx < -180 or maxx > 180 or miny < -90 or maxy > 90:
        raise ValueError("AOI coordinates must use WGS84 longitude/latitude.")
    if isinstance(minimum_valid_pixels, bool) or not isinstance(minimum_valid_pixels, int) or minimum_valid_pixels < 1:
        raise ValueError("minimum_valid_pixels must be a positive integer.")

    http = session or requests.Session()
    token = _get_access_token(http)
    assets = item.get("assets", {})
    with tempfile.TemporaryDirectory(prefix="rootpulse-s2-") as temp_dir:
        root = Path(temp_dir)
        paths = {}
        sizes = {}
        total_downloaded = 0
        needs_product_metadata = any(
            not (
                isinstance(_asset_record(item, key).get("raster:bands"), list)
                and _asset_record(item, key)["raster:bands"]
                and isinstance(_asset_record(item, key)["raster:bands"][0], dict)
                and _asset_record(item, key)["raster:bands"][0].get("scale") is not None
                and _asset_record(item, key)["raster:bands"][0].get("offset") is not None
            )
            for key in ("B04", "B08", "B11")
        )
        reflectance_calibration = None
        if needs_product_metadata:
            reflectance_calibration = _download_product_calibration(
                item, root / "MTD_MSIL2A.xml", token, http
            )["bands"]
        for key in REQUIRED_ASSETS:
            try:
                asset = _asset_record(item, key)
            except Sentinel2ProcessingError:
                asset = {}
            href = _asset_href(item, key)
            path = root / f"{key}.tif"
            sizes[key] = _download_asset(href, path, token, http)
            total_downloaded += sizes[key]
            if total_downloaded > MAX_TOTAL_ASSET_BYTES:
                raise Sentinel2ProcessingError("Combined Sentinel-2 assets exceed the configured total download limit.")
            paths[key] = path

        nir, target_crs, target_transform = _read_clipped_band(
            paths["B08"], mapping(aoi), asset=_asset_record(item, "B08"),
            reflectance_calibration=reflectance_calibration
        )
        target_shape = nir.shape
        red, _, _ = _read_clipped_band(
            paths["B04"], mapping(aoi), target_crs, target_transform, target_shape,
            Resampling.bilinear, asset=_asset_record(item, "B04"), band_key="B04",
            reflectance_calibration=reflectance_calibration,
        )
        swir, _, _ = _read_clipped_band(
            paths["B11"], mapping(aoi), target_crs, target_transform, target_shape,
            Resampling.bilinear, asset=_asset_record(item, "B11"), band_key="B11",
            reflectance_calibration=reflectance_calibration,
        )
        scl, _, _ = _read_clipped_band(
            paths["SCL"], mapping(aoi), target_crs, target_transform, target_shape,
            Resampling.nearest, is_scl=True,
        )

        finite = np.isfinite(red) & np.isfinite(nir) & np.isfinite(swir)
        reflectance_valid = (
            finite & (red >= 0) & (red <= 1.5)
            & (nir >= 0) & (nir <= 1.5)
            & (swir >= 0) & (swir <= 1.5)
        )
        scl_valid = np.isin(scl, [4, 5])
        ndvi_den = nir + red
        ndmi_den = nir + swir
        projected_geometry = transform_geom("EPSG:4326", target_crs, mapping(aoi))
        inside = geometry_mask(
            [projected_geometry],
            out_shape=nir.shape,
            transform=target_transform,
            invert=True,
            all_touched=False,
        )
        valid = inside & reflectance_valid & scl_valid & (ndvi_den > 1e-8) & (ndmi_den > 1e-8)
        valid_count = int(np.count_nonzero(valid))
        total_count = int(np.count_nonzero(inside))
        if valid_count < minimum_valid_pixels:
            return {
                "status": "INSUFFICIENT_VALID_PIXELS",
                "item_id": item.get("item_id"),
                "acquired_at": item.get("acquired_at"),
                "valid_pixel_count": valid_count,
                "total_pixel_count": total_count,
                "valid_pixel_fraction": round(valid_count / total_count, 6) if total_count else 0.0,
                "ndvi_mean": None, "ndvi_median": None,
                "ndmi_mean": None, "ndmi_median": None,
                "quality": "INSUFFICIENT",
                "operational_recommendation_allowed": False,
            }

        ndvi_grid = np.full(nir.shape, np.nan, dtype="float64")
        ndmi_grid = np.full(nir.shape, np.nan, dtype="float64")
        ndvi_grid[valid] = (nir[valid] - red[valid]) / ndvi_den[valid]
        ndmi_grid[valid] = (nir[valid] - swir[valid]) / ndmi_den[valid]
        ndvi = ndvi_grid[valid]
        ndmi = ndmi_grid[valid]
        if not np.all(np.isfinite(ndvi)) or not np.all(np.isfinite(ndmi)):
            raise Sentinel2ProcessingError("Calculated index arrays contain non-finite values.")
        subregion_summaries = summarize_equal_grid_subregions(
            ndvi_grid,
            ndmi_grid,
            valid,
            inside_mask=inside,
            minimum_valid_pixels=max(4, math.ceil(minimum_valid_pixels / 4)),
        )
        return {
            "status": "USABLE_SURFACE_INDICATORS",
            "item_id": item.get("item_id"),
            "acquired_at": item.get("acquired_at"),
            "crs": str(target_crs),
            "grid_resolution_m": abs(float(target_transform.a)),
            "resampling": {
                "B04": "bilinear_to_B08_grid_if_needed",
                "B11": "bilinear_20m_to_B08_10m_grid",
                "SCL": "nearest_to_B08_grid",
            },
            "valid_pixel_count": valid_count,
            "total_pixel_count": total_count,
            "valid_pixel_fraction": round(valid_count / total_count, 6),
            "subregion_summaries": subregion_summaries,
            "spatial_summary_layout": "EQUAL_PIXEL_GRID_2X2",
            "ndvi_mean": round(float(np.mean(ndvi)), 6),
            "ndvi_median": round(float(np.median(ndvi)), 6),
            "ndmi_mean": round(float(np.mean(ndmi)), 6),
            "ndmi_median": round(float(np.median(ndmi)), 6),
            "quality": "SCL_AND_REFLECTANCE_SCREENED",
            "asset_download_bytes": sizes,
            "processed_at_utc": datetime.now(timezone.utc).isoformat(),
            "reflectance_calibration_source": "product_metadata_xml" if reflectance_calibration is not None else "explicit_stac_or_raster_metadata",
            "root_zone_soil_moisture_estimated": False,
            "operational_recommendation_allowed": False,
            "limitations": [
                "B11 is resampled from its native 20 m grid to the B08 10 m grid; this does not create 10 m SWIR information.",
                "SCL classes 4 and 5 are retained; all other classes are excluded.",
                "NDVI/NDMI are surface spectral indicators, not root-zone soil-moisture measurements or disease diagnoses.",
                "One scene is not a time series and requires parcel-level visual QA and field validation.",
            ],
        }
