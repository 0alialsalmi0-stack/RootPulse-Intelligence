"""Copernicus CLMS SWI Global 1 km Daily V3 via Sentinel Hub BYOC.

SWI is a soil-water index with temporal response T values, not volumetric
water content and not a directly measured soil depth. Preserve its quality
flags and surface-state flag without inventing a confidence interpretation.
"""
from __future__ import annotations

import math
import os
import threading
import time
from datetime import date, datetime, timezone

import numpy as np
import rasterio
import requests
from rasterio.io import MemoryFile

from provider_resilience import request_with_retries
TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"
COLLECTION_ID = "988e0dd4-1079-44af-9d56-f128ff9c2f23"
COLLECTION_TYPE = f"byoc-{COLLECTION_ID}"
SWI_BANDS = ("SWI002", "SWI005", "SWI010", "SWI015", "SWI020", "SWI040", "SWI060", "SWI100")
# The live BYOC catalogue currently exposes only the eight SWI bands.
# QFLAG and SSF appear in the product manual but are not configured in this
# collection; never request non-existent bands or fabricate their values.
INPUT_BANDS = SWI_BANDS
T_VALUES = (2, 5, 10, 15, 20, 40, 60, 100)
_TOKEN_CACHE = {}
_TOKEN_LOCK = threading.Lock()

EVALSCRIPT = """//VERSION=3
function setup() {
  return {
    input: [{ bands: ["SWI002","SWI005","SWI010","SWI015","SWI020","SWI040","SWI060","SWI100"] }],
    output: { bands: 8, sampleType: "FLOAT32" }
  };
}
// Sentinel Hub SIMPLE mosaicking passes one sample object, not an array.
function evaluatePixel(sample) {
  const s = sample || {};
  const names = ["SWI002","SWI005","SWI010","SWI015","SWI020","SWI040","SWI060","SWI100"];
  return names.map(name => {
    const value = s[name];
    return Number.isFinite(value) ? value * 0.5 : -9999;
  });
}
"""


class CopernicusSwiError(RuntimeError):
    """Copernicus SWI OAuth, processing or raster validation error."""


def _coordinate(value, label, low, high):
    if isinstance(value, bool):
        raise CopernicusSwiError(f"{label} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CopernicusSwiError(f"{label} must be numeric.") from exc
    if not math.isfinite(number) or not low <= number <= high:
        raise CopernicusSwiError(f"{label} is outside its valid range.")
    return number


def _get_access_token(session, client_id, client_secret):
    now = time.monotonic()
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE.get(client_id)
        if cached and cached[1] > now + 60:
            return cached[0]
        try:
            response = request_with_retries(
                session, "POST", TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=(15, 45),
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (400, 401, 403):
                raise CopernicusSwiError("COPERNICUS_OAUTH_CREDENTIALS_REJECTED") from exc
            raise CopernicusSwiError(f"Copernicus OAuth token request failed ({type(exc).__name__}).") from exc
        token = payload.get("access_token") if isinstance(payload, dict) else None
        expires = payload.get("expires_in", 0) if isinstance(payload, dict) else 0
        if not isinstance(token, str) or not token or isinstance(expires, bool):
            raise CopernicusSwiError("Copernicus OAuth response lacks a valid access token.")
        try:
            lifetime = int(expires)
        except (TypeError, ValueError) as exc:
            raise CopernicusSwiError("Copernicus OAuth token lifetime is invalid.") from exc
        if lifetime < 60:
            raise CopernicusSwiError("Copernicus OAuth token lifetime is too short.")
        _TOKEN_CACHE[client_id] = (token, now + lifetime)
        return token


def _decode_geotiff(content):
    try:
        with MemoryFile(content) as memory_file:
            with memory_file.open() as dataset:
                if dataset.count != 8 or dataset.width != 1 or dataset.height != 1:
                    raise CopernicusSwiError("Copernicus SWI response must contain one 8-band pixel.")
                values = dataset.read()[:, 0, 0].astype("float64")
                if not np.isfinite(values).all():
                    raise CopernicusSwiError("Copernicus SWI raster contains non-finite values.")
                values[values == -9999] = np.nan
                return values
    except (rasterio.errors.RasterioError, OSError) as exc:
        raise CopernicusSwiError("Copernicus SWI response is not a valid GeoTIFF.") from exc


def fetch_copernicus_swi_daily(
    latitude,
    longitude,
    target_date: date,
    *,
    client_id: str | None = None,
    client_secret: str | None = None,
    session=None,
):
    """Fetch one 1 km SWI daily pixel and explicitly mark absent quality bands."""
    latitude = _coordinate(latitude, "latitude", -90, 90)
    longitude = _coordinate(longitude, "longitude", -180, 180)
    if isinstance(target_date, datetime) or not isinstance(target_date, date):
        raise CopernicusSwiError("target_date must be a calendar date.")
    if target_date < date(2015, 1, 1):
        raise CopernicusSwiError("Global SWI 1 km Daily V3 begins in 2015.")
    if target_date > datetime.now(timezone.utc).date():
        raise CopernicusSwiError("SWI target date cannot be in the future.")
    client_id = client_id or os.getenv("ROOTPULSE_CDSE_CLIENT_ID")
    client_secret = client_secret or os.getenv("ROOTPULSE_CDSE_CLIENT_SECRET")
    if not isinstance(client_id, str) or not client_id.strip() or not isinstance(client_secret, str) or not client_secret.strip():
        raise CopernicusSwiError("COPERNICUS_CDSE_OAUTH_CREDENTIALS_REQUIRED")
    http = session or requests.Session()
    token = _get_access_token(http, client_id.strip(), client_secret)
    half = 0.0045
    west, east = max(-180.0, longitude - half), min(180.0, longitude + half)
    south, north = max(-90.0, latitude - half), min(90.0, latitude + half)
    start = f"{target_date.isoformat()}T00:00:00Z"
    end = f"{target_date.isoformat()}T23:59:59Z"
    request_body = {
        "input": {
            "bounds": {
                "bbox": [west, south, east, north],
                "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"},
            },
            "data": [{
                "type": COLLECTION_TYPE,
                "dataFilter": {
                    "timeRange": {"from": start, "to": end},
                    "mosaickingOrder": "mostRecent",
                },
            }],
        },
        "output": {
            "width": 1,
            "height": 1,
            "responses": [{
                "identifier": "default",
                "format": {"type": "image/tiff"},
            }],
        },
        "evalscript": EVALSCRIPT,
    }
    try:
        response = request_with_retries(
            http, "POST", PROCESS_URL,
            json=request_body,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "image/tiff",
            },
            timeout=(20, 120),
        )
        response.raise_for_status()
        content = response.content
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            raise CopernicusSwiError("COPERNICUS_CDSE_ACCESS_DENIED_OR_TOKEN_EXPIRED") from exc
        response = getattr(exc, "response", None)
        content_type = str(getattr(response, "headers", {}).get("Content-Type", "unknown"))
        body_preview = str(getattr(response, "text", ""))[:500].replace("\\n", " ").replace("\\r", " ")
        raise CopernicusSwiError(
            f"Copernicus SWI process request failed (HTTP {status or 'unknown'}; "
            f"content-type={content_type}; response={body_preview!r})."
        ) from exc
    values = _decode_geotiff(content)
    swi = {}
    qflags = {}
    for index, t_value in enumerate(T_VALUES):
        swi_value = None if np.isnan(values[index]) else float(values[index])
        qflag_value = None
        if swi_value is not None and not 0 <= swi_value <= 100:
            raise CopernicusSwiError(f"SWI T={t_value} value is outside 0–100 percent.")
        if qflag_value is not None and not 0 <= qflag_value <= 100:
            raise CopernicusSwiError(f"SWI QFLAG T={t_value} value is outside 0–100.")
        swi[str(t_value)] = swi_value
        qflags[str(t_value)] = qflag_value
    ssf = None
    if not any(value is not None for value in swi.values()):
        raise CopernicusSwiError("Copernicus SWI returned no valid soil-water-index values.")
    return {
        "source_id": "copernicus_clms_swi_global_1km_daily_v3",
        "provider": "Copernicus Land Monitoring Service / JRC / EEA",
        "dataset": "Global Soil Water Index 1 km Daily V3",
        "collection_id": COLLECTION_ID,
        "product_version": "V3",
        "target_date": target_date.isoformat(),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "nominal_spatial_resolution_m": 1000,
        "temporal_resolution": "daily",
        "soil_water_index_percent_by_t_days": swi,
        "quality_flag_percent_by_t_days_raw": qflags,
        "surface_state_flag": ssf,
        "quality_flags_available": False,
        "quality_fields_status": "NOT_EXPOSED_BY_LIVE_BYOC_COLLECTION",
        "surface_state_flag_available": False,
        "quality_fields_availability_note": (
            "The live BYOC collection catalogue exposes only the eight SWI bands; "
            "QFLAG and SSF are documented in the product manual but are not "
            "configured in this collection. They are unavailable, not zero."
        ),
        "surface_state_categories": {
            "0": "unknown", "1": "unfrozen", "2": "frozen", "3": "melting_or_surface_water"
        },
        "scaling_applied": "UINT8 source bands multiplied by 0.5; offset 0",
        "evidence_class": "MODEL_DERIVED_SOIL_WATER_INDEX",
        "is_volumetric_soil_moisture": False,
        "is_direct_root_zone_depth_measurement": False,
        "t_values_are_temporal_response_days_not_physical_depths": True,
        "credentials_required": True,
        "operational_recommendation_allowed": False,
        "limitations": [
            "SWI is a temporally integrated soil-water index, not volumetric water content.",
            "T values describe temporal response/integration, not a measured soil depth.",
            "QFLAG and SSF are unavailable in the currently configured BYOC collection; no quality values are fabricated.",
            "A 1 km pixel is not a farm-boundary average.",
        ],
    }
