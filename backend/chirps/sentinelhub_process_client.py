"""Copernicus Sentinel Hub Process API for AOI-limited S2 indices and S1 RTC.

Uses machine-to-machine OAuth and requests only the parcel bounding box. All
raster interpretation, masking and statistics are performed locally with
Rasterio/NumPy. Sentinel-1 outputs are terrain-corrected gamma0 backscatter,
not direct soil-moisture measurements.
"""
from __future__ import annotations

import math
import os
from typing import Any

import numpy as np
import rasterio
import requests
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.warp import transform_geom
from shapely.geometry import shape
from sentinel2_spatial_subregions import summarize_equal_grid_subregions

from copernicus_swi_client import (
    CopernicusSwiError,
    _get_access_token as get_cdse_client_token,
)
from provider_resilience import request_with_retries


PROCESS_URL = "https://sh.dataspace.copernicus.eu/process/v1"
CONNECT_TIMEOUT_SECONDS = 15
READ_TIMEOUT_SECONDS = 180
MAX_AOI_PIXELS = 4_000_000


class SentinelHubProcessError(RuntimeError):
    """Raised when Sentinel Hub Process API data or raster validation fails."""


def _access_token(session: requests.Session) -> str:
    client_id = os.getenv("ROOTPULSE_CDSE_CLIENT_ID", "").strip()
    client_secret = os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET", "")
    if client_id or client_secret:
        if not client_id or not client_secret:
            raise SentinelHubProcessError(
                "Both ROOTPULSE_CDSE_CLIENT_ID and ROOTPULSE_CDSE_CLIENT_SECRET are required together."
            )
        try:
            return get_cdse_client_token(session, client_id, client_secret)
        except CopernicusSwiError as exc:
            raise SentinelHubProcessError(
                "Copernicus Data Space client-credentials authentication failed."
            ) from exc

    # Render already supports these server-side credentials for deployments
    # that have not provisioned a machine OAuth client.
    username = os.getenv("CDSE_USERNAME", "").strip()
    password = os.getenv("CDSE_PASSWORD", "")
    if not username and not password:
        raise SentinelHubProcessError(
            "Configure a complete CDSE machine-credential pair or user-credential pair."
        )
    if not username or not password:
        raise SentinelHubProcessError(
            "Both CDSE_USERNAME and CDSE_PASSWORD are required together."
        )
    token_url = (
        "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
        "protocol/openid-connect/token"
    )
    response = None
    try:
        response = request_with_retries(
            session,
            "post",
            token_url,
            max_attempts=3,
            base_delay_seconds=0.5,
            max_delay_seconds=4.0,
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
        raise SentinelHubProcessError(
            "Copernicus Data Space user-credential authentication failed."
        ) from exc
    finally:
        if response is not None:
            response.close()
    if not isinstance(token, str) or not token:
        raise SentinelHubProcessError(
            "Copernicus Data Space authentication response contained no access token."
        )
    return token


def _projected_aoi(geometry: dict) -> tuple[dict, tuple[float, float, float, float], str]:
    if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("AOI must be a GeoJSON Polygon or MultiPolygon in WGS84.")
    aoi = shape(geometry)
    if aoi.is_empty or not aoi.is_valid or aoi.area <= 0:
        raise ValueError("AOI must be valid and non-empty.")
    min_lon, min_lat, max_lon, max_lat = aoi.bounds
    if min_lon < -180 or max_lon > 180 or min_lat < -90 or max_lat > 90:
        raise ValueError("AOI coordinates must be longitude/latitude.")
    lon = (min_lon + max_lon) / 2.0
    lat = (min_lat + max_lat) / 2.0
    zone = max(1, min(60, int((lon + 180.0) // 6.0) + 1))
    epsg = (32600 if lat >= 0 else 32700) + zone
    crs = f"EPSG:{epsg}"
    projected = transform_geom("EPSG:4326", crs, geometry)
    projected_shape = shape(projected)
    if projected_shape.is_empty or not projected_shape.is_valid:
        raise ValueError("AOI could not be transformed to its local UTM CRS.")
    return projected, projected_shape.bounds, crs


def _fetch_process_raster(
    data_type: str,
    geometry: dict,
    time_from: str,
    time_to: str,
    resolution_m: int,
    data_filter: dict,
    processing: dict | None,
    evalscript: str,
    expected_bands: int,
    session: requests.Session | None = None,
) -> tuple[np.ndarray, dict, np.ndarray, dict]:
    if not isinstance(time_from, str) or not isinstance(time_to, str) or time_to <= time_from:
        raise ValueError("A valid ISO-8601 UTC time range is required.")
    if isinstance(resolution_m, bool) or not isinstance(resolution_m, int) or not 5 <= resolution_m <= 100:
        raise ValueError("resolution_m must be an integer from 5 to 100.")
    projected, bounds, crs = _projected_aoi(geometry)
    west, south, east, north = bounds
    width = max(1, math.ceil((east - west) / resolution_m))
    height = max(1, math.ceil((north - south) / resolution_m))
    if width * height > MAX_AOI_PIXELS:
        raise SentinelHubProcessError("AOI output exceeds the configured pixel limit.")

    request_body: dict[str, Any] = {
        "input": {
            "bounds": {
                "bbox": [west, south, east, north],
                "properties": {
                    "crs": f"http://www.opengis.net/def/crs/EPSG/0/{crs.split(':')[1]}"
                },
            },
            "data": [{
                "type": data_type,
                "dataFilter": {
                    "timeRange": {"from": time_from, "to": time_to},
                    **data_filter,
                },
                **({"processing": processing} if processing else {}),
            }],
        },
        "output": {
            "width": width,
            "height": height,
            "responses": [{
                "identifier": "default",
                "format": {"type": "image/tiff"},
            }],
        },
        "evalscript": evalscript,
    }

    owns_session = session is None
    http = session or requests.Session()
    response = None
    try:
        token = _access_token(http)
        response = request_with_retries(
            http,
            "post",
            PROCESS_URL,
            max_attempts=3,
            base_delay_seconds=0.5,
            max_delay_seconds=4.0,
            json=request_body,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "image/tiff",
                "Content-Type": "application/json",
            },
            timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
        )
        response.raise_for_status()
        payload = response.content
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        raise SentinelHubProcessError(
            f"Copernicus Process API request failed (HTTP {status or 'transport'})."
        ) from exc
    finally:
        if response is not None:
            response.close()
        if owns_session:
            http.close()

    if not payload:
        raise SentinelHubProcessError("Copernicus Process API returned an empty raster.")
    try:
        with MemoryFile(payload) as memory_file:
            with memory_file.open() as dataset:
                if dataset.count != expected_bands:
                    raise SentinelHubProcessError(
                        f"Process API returned {dataset.count} bands; expected {expected_bands}."
                    )
                if dataset.crs is None or dataset.width * dataset.height > MAX_AOI_PIXELS:
                    raise SentinelHubProcessError("Process API raster has invalid CRS or dimensions.")
                arrays = dataset.read(masked=True)
                profile = {
                    "crs": dataset.crs.to_string(),
                    "transform": list(dataset.transform),
                    "width": dataset.width,
                    "height": dataset.height,
                    "resolution_x_m": abs(float(dataset.transform.a)),
                    "resolution_y_m": abs(float(dataset.transform.e)),
                }
                inside = geometry_mask(
                    [projected],
                    out_shape=(dataset.height, dataset.width),
                    transform=dataset.transform,
                    invert=True,
                    all_touched=False,
                )
    except (rasterio.errors.RasterioError, ValueError) as exc:
        raise SentinelHubProcessError("Process API response is not a readable georeferenced GeoTIFF.") from exc

    return arrays, profile, inside, request_body


S2_EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: [{
      bands: ["B04", "B08", "B11", "SCL", "dataMask"],
      units: ["REFLECTANCE", "REFLECTANCE", "REFLECTANCE", "DN", "DN"]
    }],
    output: { id: "default", bands: 5, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  return [sample.B04, sample.B08, sample.B11, sample.SCL, sample.dataMask];
}
"""


def fetch_sentinel2_surface_indicators(
    geometry: dict,
    time_from: str,
    time_to: str,
    cloud_cover_max: int = 80,
    resolution_m: int = 20,
    minimum_valid_pixels: int = 25,
    session: requests.Session | None = None,
) -> dict:
    if isinstance(cloud_cover_max, bool) or not isinstance(cloud_cover_max, int) or not 0 <= cloud_cover_max <= 100:
        raise ValueError("cloud_cover_max must be an integer from 0 to 100.")
    if isinstance(minimum_valid_pixels, bool) or not isinstance(minimum_valid_pixels, int) or minimum_valid_pixels < 1:
        raise ValueError("minimum_valid_pixels must be a positive integer.")
    arrays, profile, inside, request_body = _fetch_process_raster(
        "sentinel-2-l2a",
        geometry,
        time_from,
        time_to,
        resolution_m,
        {"maxCloudCoverage": cloud_cover_max, "mosaickingOrder": "leastCC"},
        None,
        S2_EVALSCRIPT,
        5,
        session,
    )
    red = np.asarray(arrays[0].filled(np.nan), dtype="float64")
    nir = np.asarray(arrays[1].filled(np.nan), dtype="float64")
    swir = np.asarray(arrays[2].filled(np.nan), dtype="float64")
    scl = np.asarray(arrays[3].filled(0), dtype="float64")
    data_mask = np.asarray(arrays[4].filled(0), dtype="float64")
    finite = np.isfinite(red) & np.isfinite(nir) & np.isfinite(swir)
    reflectance_valid = (
        finite
        & (red >= 0) & (red <= 1.5)
        & (nir >= 0) & (nir <= 1.5)
        & (swir >= 0) & (swir <= 1.5)
    )
    scl_valid = np.isin(np.rint(scl).astype("int16"), [4, 5])
    ndvi_den = nir + red
    ndmi_den = nir + swir
    valid = inside & (data_mask > 0) & reflectance_valid & scl_valid & (ndvi_den > 1e-8) & (ndmi_den > 1e-8)
    valid_count = int(np.count_nonzero(valid))
    total_count = int(np.count_nonzero(inside))
    if valid_count < minimum_valid_pixels:
        scl_values, scl_counts = np.unique(np.rint(scl[inside]).astype("int16"), return_counts=True) if total_count else (np.array([], dtype="int16"), np.array([], dtype="int64"))
        diagnostics = {
            "aoi_pixel_count": total_count,
            "data_mask_valid_pixels": int(np.count_nonzero(inside & (data_mask > 0))),
            "reflectance_valid_pixels": int(np.count_nonzero(inside & reflectance_valid)),
            "accepted_scl_pixels": int(np.count_nonzero(inside & scl_valid)),
            "scl_class_histogram": {
                str(int(value)): int(count) for value, count in zip(scl_values, scl_counts)
            },
            "positive_ndvi_denominator_pixels": int(np.count_nonzero(inside & (ndvi_den > 1e-8))),
            "positive_ndmi_denominator_pixels": int(np.count_nonzero(inside & (ndmi_den > 1e-8))),
        }
        raise SentinelHubProcessError(
            f"Sentinel-2 has only {valid_count} valid AOI pixels; minimum is {minimum_valid_pixels}; "
            f"quality diagnostics={diagnostics}."
        )
    ndvi_grid = np.full(nir.shape, np.nan, dtype="float64")
    ndmi_grid = np.full(nir.shape, np.nan, dtype="float64")
    ndvi_grid[valid] = (nir[valid] - red[valid]) / ndvi_den[valid]
    ndmi_grid[valid] = (nir[valid] - swir[valid]) / ndmi_den[valid]
    ndvi = ndvi_grid[valid]
    ndmi = ndmi_grid[valid]
    subregion_summaries = summarize_equal_grid_subregions(
        ndvi_grid,
        ndmi_grid,
        valid,
        inside_mask=inside,
        minimum_valid_pixels=max(4, math.ceil(minimum_valid_pixels / 4)),
    )
    return {
        "status": "USABLE_SURFACE_INDICATORS",
        "provider": "Copernicus Data Space Sentinel Hub Process API",
        "collection": "sentinel-2-l2a",
        "time_range": {"from": time_from, "to": time_to},
        "cloud_cover_max_percent": cloud_cover_max,
        "grid": profile,
        "valid_pixel_count": valid_count,
        "aoi_pixel_count": total_count,
        "valid_pixel_fraction": round(valid_count / total_count, 6) if total_count else 0.0,
        "subregion_summaries": subregion_summaries,
        "spatial_summary_layout": "EQUAL_PIXEL_GRID_2X2",
        "scl_classes_accepted": [4, 5],
        "ndvi_mean": float(np.mean(ndvi)),
        "ndvi_median": float(np.median(ndvi)),
        "ndvi_p10": float(np.percentile(ndvi, 10)),
        "ndvi_p90": float(np.percentile(ndvi, 90)),
        "ndmi_mean": float(np.mean(ndmi)),
        "ndmi_median": float(np.median(ndmi)),
        "ndmi_p10": float(np.percentile(ndmi, 10)),
        "ndmi_p90": float(np.percentile(ndmi, 90)),
        "root_zone_soil_moisture_estimated": False,
        "volumetric_soil_moisture_inferred": False,
        "operational_recommendation_allowed": False,
        "processing_request": {
            "data_type": request_body["input"]["data"][0]["type"],
            "resolution_m": resolution_m,
            "mosaicking_order": "leastCC",
        },
    }


S1_EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: ["VV", "VH", "localIncidenceAngle", "scatteringArea", "shadowMask", "dataMask"],
    output: { id: "default", bands: 6, sampleType: "FLOAT32" }
  };
}
function evaluatePixel(sample) {
  return [
    sample.VV,
    sample.VH,
    sample.localIncidenceAngle,
    sample.scatteringArea,
    sample.shadowMask,
    sample.dataMask
  ];
}
"""


def fetch_sentinel1_terrain_corrected_backscatter(
    geometry: dict,
    time_from: str,
    time_to: str,
    resolution_m: int = 20,
    minimum_valid_pixels: int = 25,
    session: requests.Session | None = None,
) -> dict:
    if isinstance(minimum_valid_pixels, bool) or not isinstance(minimum_valid_pixels, int) or minimum_valid_pixels < 1:
        raise ValueError("minimum_valid_pixels must be a positive integer.")
    arrays, profile, inside, request_body = _fetch_process_raster(
        "sentinel-1-grd",
        geometry,
        time_from,
        time_to,
        resolution_m,
        {
            "acquisitionMode": "IW",
            "polarization": "DV",
            "mosaickingOrder": "mostRecent",
        },
        {
            "orthorectify": "true",
            "backCoeff": "GAMMA0_TERRAIN",
            "demInstance": "COPERNICUS_30",
            "speckleFilter": {
                "type": "LEE",
                "windowSizeX": 3,
                "windowSizeY": 3,
            },
        },
        S1_EVALSCRIPT,
        6,
        session,
    )
    vv = np.asarray(arrays[0].filled(np.nan), dtype="float64")
    vh = np.asarray(arrays[1].filled(np.nan), dtype="float64")
    incidence = np.asarray(arrays[2].filled(np.nan), dtype="float64")
    scattering_area = np.asarray(arrays[3].filled(np.nan), dtype="float64")
    shadow_mask = np.asarray(arrays[4].filled(1), dtype="float64")
    data_mask = np.asarray(arrays[5].filled(0), dtype="float64")
    valid = (
        inside & (data_mask > 0)
        & np.isfinite(vv) & np.isfinite(vh) & np.isfinite(incidence)
        & np.isfinite(scattering_area) & np.isfinite(shadow_mask)
        & (shadow_mask < 0.5)
        & (vv > 0) & (vh > 0)
    )
    valid_count = int(np.count_nonzero(valid))
    total_count = int(np.count_nonzero(inside))
    if valid_count < minimum_valid_pixels:
        raise SentinelHubProcessError(
            f"Sentinel-1 has only {valid_count} valid AOI pixels; minimum is {minimum_valid_pixels}."
        )
    vv_db = 10.0 * np.log10(vv[valid])
    vh_db = 10.0 * np.log10(vh[valid])
    ratio_db = vv_db - vh_db
    return {
        "status": "USABLE_TERRAIN_CORRECTED_BACKSCATTER",
        "provider": "Copernicus Data Space Sentinel Hub Process API",
        "collection": "sentinel-1-grd",
        "time_range": {"from": time_from, "to": time_to},
        "polarization": "VV+VH (dual polarization)",
        "acquisition_mode": "IW",
        "backscatter_coefficient": "GAMMA0_TERRAIN",
        "orthorectified": True,
        "dem": "COPERNICUS_30",
        "speckle_filter": "LEE_3x3",
        "radar_shadow_mask_applied": True,
        "grid": profile,
        "valid_pixel_count": valid_count,
        "aoi_pixel_count": total_count,
        "valid_pixel_fraction": round(valid_count / total_count, 6) if total_count else 0.0,
        "radar_shadow_rejected_pixel_count": int(np.count_nonzero(inside & (data_mask > 0) & (shadow_mask >= 0.5))),
        "mean_scattering_area": float(np.mean(scattering_area[valid])),
        "gamma0_vv_db_mean": float(np.mean(vv_db)),
        "gamma0_vv_db_median": float(np.median(vv_db)),
        "gamma0_vh_db_mean": float(np.mean(vh_db)),
        "gamma0_vh_db_median": float(np.median(vh_db)),
        "vv_vh_ratio_db_median": float(np.median(ratio_db)),
        "local_incidence_angle_deg_median": float(np.median(incidence[valid])),
        "root_zone_soil_moisture_estimated": False,
        "soil_moisture_inferred": False,
        "operational_recommendation_allowed": False,
        "processing_request": {
            "data_type": request_body["input"]["data"][0]["type"],
            "backCoeff": "GAMMA0_TERRAIN",
            "orthorectify": True,
            "resolution_m": resolution_m,
        },
    }
