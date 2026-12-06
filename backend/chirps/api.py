"""RootPulse rainfall REST API.

ClimateSERV and Open-Meteo are exposed as separate providers.
Raw precipitation is never converted into effective rainfall here.
"""

from __future__ import annotations

import hmac
import logging
import math
import os

from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    status,
)
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from climateserv_client import (
    ClimateServClient,
    ClimateServConfig,
    ClimateServError,
)
from open_meteo_rainfall import (
    OpenMeteoError,
    fetch_daily_rainfall,
)


logger = logging.getLogger("rootpulse.api")

MAX_REQUEST_DAYS = 31
CLIMATESERV_MAX_WAIT_SECONDS = 75


app = FastAPI(
    title="RootPulse Rainfall API",
    version="1.0.0",
    description=(
        "Rainfall retrieval API for ClimateSERV and Open-Meteo. "
        "Providers remain separate. Raw precipitation is not "
        "effective rainfall and is not an irrigation recommendation."
    ),
    docs_url="/docs",
    redoc_url=None,
)


class RainfallRequest(BaseModel):
    """Validated WGS84 point and inclusive date interval."""

    model_config = ConfigDict(extra="forbid")

    longitude: float = Field(ge=-180.0, le=180.0)
    latitude: float = Field(ge=-90.0, le=90.0)
    start_date: date
    end_date: date

    @field_validator("longitude", "latitude")
    @classmethod
    def validate_finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinates must be finite numbers.")
        return value

    @model_validator(mode="after")
    def validate_date_interval(self) -> "RainfallRequest":
        if self.end_date < self.start_date:
            raise ValueError(
                "end_date must not be earlier than start_date."
            )

        number_of_days = (
            self.end_date - self.start_date
        ).days + 1

        if number_of_days > MAX_REQUEST_DAYS:
            raise ValueError(
                f"Maximum request interval is {MAX_REQUEST_DAYS} "
                "calendar days, inclusive."
            )

        return self


def authenticate(
    authorization: str | None = Header(default=None),
) -> None:
    """Require a Bearer token when configured.

    In production, a missing token configuration disables protected
    endpoints instead of silently exposing them.
    """

    expected_token = os.getenv(
        "ROOTPULSE_API_TOKEN",
        "",
    ).strip()

    production = (
        os.getenv("APP_ENV", "").strip().lower()
        == "production"
    )

    if not expected_token:
        if production:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API authentication is not configured.",
            )
        return

    scheme, separator, supplied_token = (
        authorization or ""
    ).partition(" ")

    if (
        not separator
        or scheme.lower() != "bearer"
        or not supplied_token
        or not hmac.compare_digest(
            supplied_token,
            expected_token,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid Bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.middleware("http")
async def request_metadata(
    request: Request,
    call_next,
):
    """Attach a request identifier and disable response caching."""

    request_id = str(uuid4())
    request.state.request_id = request_id

    response = await call_next(request)

    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"

    return response


def get_request_id(request: Request) -> str:
    return request.state.request_id


@app.get(
    "/healthz",
    tags=["operations"],
)
async def health_check():
    """Health check; deliberately does not call external providers."""

    token_configured = bool(
        os.getenv("ROOTPULSE_API_TOKEN", "").strip()
    )

    return {
        "status": "ok",
        "service": "rootpulse-rainfall-api",
        "api_version": "1.0.0",
        "authentication_configured": token_configured,
        "effective_rainfall_calculated": False,
        "timestamp_utc": datetime.now(
            timezone.utc
        ).isoformat(),
    }


@app.get(
    "/v1/providers",
    tags=["metadata"],
    dependencies=[Depends(authenticate)],
)
async def list_providers():
    """Return provider metadata without merging provider datasets."""

    return {
        "providers": [
            {
                "id": "climateserv_chirps",
                "provider": "ClimateSERV / SERVIR",
                "dataset": "UCSB CHIRPS daily rainfall",
                "lineage": (
                    "CHIRPS v2.0 endpoint lineage; "
                    "the API response does not expose a version field"
                ),
                "role": "satellite rainfall product",
                "substitution_allowed": False,
            },
            {
                "id": "open_meteo_archive",
                "provider": "Open-Meteo",
                "dataset": (
                    "Historical Weather API precipitation_sum"
                ),
                "lineage": (
                    "Best Match; exact model not pinned"
                ),
                "role": "independent gridded weather comparison",
                "substitution_allowed": False,
            },
            {
                "id": "chirps_v3_direct_cog",
                "provider": "Climate Hazards Center",
                "dataset": "CHIRPS v3 daily final COG",
                "lineage": (
                    "Version 3.0; rnl uses ERA5 daily allocation, "
                    "sat uses IMERG Late V07 daily allocation"
                ),
                "role": "primary satellite-gauge blended rainfall dataset",
                "substitution_allowed": False,
            },
            {
                "id": "copernicus_dataspace_stac",
                "provider": "Copernicus Data Space Ecosystem",
                "dataset": "Sentinel-1 GRD and Sentinel-2 L2A STAC catalogue",
                "lineage": "Copernicus STAC item identifiers and acquisition metadata",
                "role": "satellite acquisition discovery; metadata only",
                "substitution_allowed": False,
            },
        ],
        "policy": {
            "rainfall_unit": "mm/day",
            "missing_values": "preserved_as_null",
            "effective_rainfall": "not_calculated",
            "cross_provider_merge": False,
        },
    }


@app.post(
    "/v1/rainfall/climateserv",
    tags=["rainfall"],
    dependencies=[Depends(authenticate)],
)
async def get_climateserv_rainfall(
    payload: RainfallRequest,
    request: Request,
):
    """Retrieve daily rainfall from the existing ClimateSERV adapter."""

    request_id = get_request_id(request)

    try:
        config = ClimateServConfig(
            max_wait_seconds=CLIMATESERV_MAX_WAIT_SECONDS,
        )

        client = ClimateServClient(config=config)

        result = await run_in_threadpool(
            client.fetch_daily_point,
            payload.longitude,
            payload.latitude,
            payload.start_date,
            payload.end_date,
        )

        return {
            "request_id": request_id,
            "source_id": "climateserv_chirps",
            "retrieved_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "data": result,
            "effective_rainfall_mm": None,
            "scientific_note": (
                "This response contains raw provider precipitation. "
                "Effective rainfall has not been calculated. "
                "Do not pass raw precipitation directly into "
                "CropWaterRequirementEngine as effective rainfall."
            ),
        }

    except ClimateServError as exc:
        error_message = str(exc)
        is_timeout = (
            "timeout" in error_message.lower()
            or "timed out" in error_message.lower()
        )

        logger.warning(
            "ClimateSERV failure request_id=%s error=%s",
            request_id,
            error_message,
        )

        raise HTTPException(
            status_code=(
                status.HTTP_504_GATEWAY_TIMEOUT
                if is_timeout
                else status.HTTP_502_BAD_GATEWAY
            ),
            detail={
                "request_id": request_id,
                "error": (
                    "upstream_timeout"
                    if is_timeout
                    else "climateserv_unavailable"
                ),
                "detail": (
                    "ClimateSERV did not return a complete "
                    "valid daily rainfall series."
                ),
            },
        ) from exc

    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_request",
                "detail": str(exc),
            },
        ) from exc

    except Exception as exc:
        logger.exception(
            "Unexpected ClimateSERV error request_id=%s",
            request_id,
        )

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "provider_error",
                "detail": "Rainfall provider request failed.",
            },
        ) from exc


@app.post(
    "/v1/rainfall/open-meteo",
    tags=["rainfall"],
    dependencies=[Depends(authenticate)],
)
async def get_open_meteo_rainfall(
    payload: RainfallRequest,
    request: Request,
):
    """Retrieve independent historical precipitation from Open-Meteo."""

    request_id = get_request_id(request)

    try:
        result = await run_in_threadpool(
            fetch_daily_rainfall,
            payload.longitude,
            payload.latitude,
            payload.start_date,
            payload.end_date,
        )

        return {
            "request_id": request_id,
            "source_id": "open_meteo_archive",
            "retrieved_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "data": result,
            "effective_rainfall_mm": None,
            "scientific_note": (
                "Open-Meteo is a separate gridded weather product, "
                "not CHIRPS. Effective rainfall has not been "
                "calculated and no source substitution is performed."
            ),
        }

    except OpenMeteoError as exc:
        logger.warning(
            "Open-Meteo failure request_id=%s error=%s",
            request_id,
            str(exc),
        )

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "open_meteo_unavailable",
                "detail": (
                    "Open-Meteo did not return a complete "
                    "valid daily rainfall series."
                ),
            },
        ) from exc

    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_request",
                "detail": str(exc),
            },
        ) from exc

    except Exception as exc:
        logger.exception(
            "Unexpected Open-Meteo error request_id=%s",
            request_id,
        )

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "provider_error",
                "detail": "Rainfall provider request failed.",
            },
        ) from exc


# Copernicus satellite acquisition catalogue.
# This endpoint returns STAC metadata only; raster processing is separate.
from typing import Literal

from copernicus_stac import (
    CopernicusStacError,
    search_items as search_copernicus_items,
)


class EarthObservationSearchRequest(BaseModel):
    """Validated request for satellite acquisition discovery."""

    model_config = ConfigDict(extra="forbid")

    intersects: dict
    start_datetime: str = Field(min_length=20, max_length=40)
    end_datetime: str = Field(min_length=20, max_length=40)
    collection: Literal["sentinel-2-l2a", "sentinel-1-grd"] = "sentinel-2-l2a"
    limit: int = Field(default=20, ge=1, le=50)
    cloud_cover_max: float | None = Field(default=None, ge=0, le=100)


@app.post(
    "/v1/earth-observation/search",
    tags=["earth-observation"],
    dependencies=[Depends(authenticate)],
)
async def search_earth_observation(
    payload: EarthObservationSearchRequest,
    request: Request,
):
    """Discover Sentinel acquisitions intersecting a farm/area geometry."""

    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            search_copernicus_items,
            payload.intersects,
            payload.start_datetime,
            payload.end_datetime,
            payload.collection,
            payload.limit,
            payload.cloud_cover_max,
        )
        return {
            "request_id": request_id,
            "source_id": "copernicus_dataspace_stac",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "data": result,
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_earth_observation_query",
                "detail": str(exc),
            },
        ) from exc
    except CopernicusStacError as exc:
        logger.warning(
            "Copernicus STAC failure request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "copernicus_catalogue_unavailable",
                "detail": "Copernicus STAC did not return valid catalogue metadata.",
            },
        ) from exc


# Direct CHIRPS v3 final COG extraction. This is separate from the
# ClimateSERV CHIRPS v2 lineage endpoint above.
from datetime import date as calendar_date

from chirps_v3_remote import (
    ChirpsV3RemoteError,
    fetch_daily_geometry as fetch_chirps_v3_geometry,
)


class ChirpsV3GeometryRequest(BaseModel):
    """Daily CHIRPS v3 extraction for a WGS84 point or farm polygon."""

    model_config = ConfigDict(extra="forbid")

    geometry: dict
    start_date: calendar_date
    end_date: calendar_date
    product: Literal["rnl", "sat"] = "rnl"


@app.post(
    "/v1/rainfall/chirps-v3",
    tags=["rainfall"],
    dependencies=[Depends(authenticate)],
)
async def get_chirps_v3_rainfall(
    payload: ChirpsV3GeometryRequest,
    request: Request,
):
    """Extract direct CHIRPS v3 final daily COG data for a geometry."""

    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            fetch_chirps_v3_geometry,
            payload.geometry,
            payload.start_date,
            payload.end_date,
            payload.product,
        )
        return {
            "request_id": request_id,
            "source_id": "chirps_v3_direct_cog",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "data": result,
            "effective_rainfall_mm": None,
            "scientific_note": (
                "CHIRPS v3 daily values are pentad-constrained temporal "
                "disaggregations. rnl uses ERA5 and sat uses IMERG Late V07. "
                "They are raw precipitation estimates, not effective rainfall "
                "and not irrigation recommendations. Prefer pentadal totals "
                "where the scientific question allows."
            ),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_chirps_v3_request",
                "detail": str(exc),
            },
        ) from exc
    except ChirpsV3RemoteError as exc:
        logger.warning(
            "CHIRPS v3 remote COG failure request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "chirps_v3_source_unavailable",
                "detail": (
                    "The requested CHIRPS v3 final COG could not be read. "
                    "The source may not yet have published the date."
                ),
            },
        ) from exc
