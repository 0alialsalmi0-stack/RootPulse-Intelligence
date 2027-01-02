"""RootPulse rainfall REST API.

ClimateSERV and Open-Meteo are exposed as separate providers.
Raw precipitation is never converted into effective rainfall here.
"""

from __future__ import annotations

import hmac
import hashlib
import json
import logging
import math
import os
import threading
import time
from pathlib import Path
from provider_resilience import provider_cache_status
from pilot_auth import (
    PilotAuthError,
    issue_access_token,
    pilot_auth_configured,
    verify_access_token,
    verify_password,
)
from farmer_store import (
    FarmRecordConflict,
    FarmRecordNotFound,
    FarmStoreNotConfigured,
    FarmStoreUnavailable,
    farmer_database_readiness,
    archive_farm,
    archive_plot,
    create_assessment,
    complete_evidence_snapshot,
    get_evidence_snapshot,
    claim_due_evidence_refresh_targets,
    count_due_evidence_refresh_targets,
    list_evidence_snapshots,
    start_evidence_snapshot,
    create_farm,
    create_operation,
    create_plot,
    get_farm,
    get_plot,
    list_assessments,
    list_farms,
    list_operations,
    list_plots,
    update_farm,
    update_plot,
)
from typing import Any, Literal

from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Security,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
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
from weather_forecast import (
    WeatherForecastError,
    get_forecast,
)
from effective_rainfall import estimate_monthly_effective_rainfall
from irrigation_advisory import calculate_daily_irrigation_advisory
from crop_reference_catalog import list_crop_references
from fao56_pm import Fao56Et0Error, calculate_fao56_et0_daily
from reference_catalogs import (
    ReferenceCatalogueError,
    get_soil_reference_catalog,
    get_irrigation_reference_catalog,
)
from plot_validation import validate_plot_geometry
from historical_weather import HistoricalWeatherError, fetch_historical_weather
from historical_forecast import HistoricalForecastError, fetch_historical_forecast
from weather_comparison import WeatherComparisonError, compare_weather_products

from evidence_range_fusion import EvidenceFusionError, fuse_parameter_ranges
from parcel_intelligence import ParcelIntelligenceError, build_parcel_intelligence
from farm_evidence_assessment import (
    FarmEvidenceAssessmentError,
    assess_farm_evidence,
)
from farm_evidence_ingestion import (
    FarmEvidenceCollectionError,
    collect_farm_evidence,
)
from farm_evidence_pipeline import (
    FarmEvidenceEvaluationError,
    evaluate_farm_evidence,
)
from bounded_water_balance import (
    BoundedWaterBalanceError,
    analyze_bounded_root_zone_balance,
)
from weather_hazard_assessment import (
    WeatherHazardAssessmentError,
    assess_weather_hazards,
)
from hydrology_analysis import HydrologyAnalysisError
from srtm_hydrology_pipeline import (
    SrtmHydrologyPipelineError,
    run_srtm_catchment_pipeline,
)
from flash_flood_screening import (
    FlashFloodScreeningError,
    assess_flash_flood_screen,
)
from gpm_imerg_basin_aggregator import (
    GpmImergBasinAggregationError,
    fetch_gpm_imerg_basin_half_hourly,
)
from crop_health_screening import (
    CropHealthScreeningError,
    assess_date_palm_graphiola_context,
    assess_red_palm_weevil_surveillance,
    assess_bactrocera_zonata_surveillance,
    assess_yemen_coffee_berry_moth_differential,
    assess_sorghum_early_pest_surveillance,
)
from agronomic_reference_resolver import (
    AgronomicReferenceResolutionError,
    resolve_yemen_crop_references,
)
from data_source_catalog import (
    DataSourceCatalogError,
    SOURCE_STATUS_DEFINITIONS,
    list_data_sources,
    load_data_source_catalog,
)
from wapor_v3_client import (
    WaPORClientError,
    WaPORUnavailableError,
    WaPORMetadataError,
    WaPORV3Client,
)


logger = logging.getLogger("rootpulse.api")

MAX_REQUEST_DAYS = 31
CLIMATESERV_MAX_WAIT_SECONDS = 75


app = FastAPI(
    title="RootPulse Rainfall API",
    version="1.1.0",
    description=(
        "Agricultural weather and rainfall evidence API for RootPulse. "
        "Forecast ET0 and raw precipitation preserve provenance; "
        "effective rainfall is a separate monthly estimate endpoint."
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


class WaPORPolygonSummaryRequest(BaseModel):
    """A farm polygon and one explicitly selected, dated WaPOR v3 raster."""

    model_config = ConfigDict(extra="forbid")

    mapset_code: str = Field(pattern=r"^L[12]-[A-Z0-9]+-[A-Z]$")
    raster_code: str = Field(min_length=1, max_length=160)
    geometry: dict[str, Any]


class FarmIngestionContext(BaseModel):
    """Existing saved farm context; no new farmer questionnaire is required."""

    model_config = ConfigDict(extra="forbid")

    farm_id: str = Field(min_length=1, max_length=128)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    crop_code: str | None = Field(default=None, max_length=64)
    planting_date_iso: date | None = None
    geometry: dict[str, Any] | None = None

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_farm_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Farm coordinates must be finite.")
        return value


class FarmEvidenceIngestionRequest(BaseModel):
    """Collect provider evidence from the farm context supplied in this request; does not persist it."""

    model_config = ConfigDict(extra="forbid")

    farm: FarmIngestionContext
    assessment_date: date
    forecast_days: int = Field(default=7, ge=1, le=7)


class FarmCreateRequest(BaseModel):
    """Create or idempotently update one farmer-owned farm."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    client_farm_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("timezone")
    @classmethod
    def validate_farm_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone must be a valid IANA time-zone name.") from exc
        return value

    @field_validator("name")
    @classmethod
    def normalize_farm_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Farm name must not be blank.")
        return value

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be supplied together.")
        if self.latitude is not None and (
            not math.isfinite(self.latitude) or not math.isfinite(self.longitude)
        ):
            raise ValueError("Farm coordinates must be finite.")
        return self


class PlotCreateRequest(BaseModel):
    """Create or idempotently update a farmer-owned plot."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    geometry_geojson: dict[str, Any]
    crop_code: str | None = Field(default=None, max_length=64)
    planting_date: date | None = None
    area_m2: float | None = Field(default=None, gt=0, le=1_000_000_000)
    client_plot_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def normalize_plot_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Plot name must not be blank.")
        return value


class FarmUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_farm_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone must be a valid IANA time-zone name.") from exc
        return value

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one farm field must be supplied.")
        if ("latitude" in self.model_fields_set) != ("longitude" in self.model_fields_set):
            raise ValueError("latitude and longitude must be updated together.")
        if self.name is not None and not self.name.strip():
            raise ValueError("Farm name must not be blank.")
        return self


class PlotUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    geometry_geojson: dict[str, Any] | None = None
    crop_code: str | None = Field(default=None, max_length=64)
    planting_date: date | None = None
    area_m2: float | None = Field(default=None, gt=0, le=1_000_000_000)

    @model_validator(mode="after")
    def validate_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one plot field must be supplied.")
        if self.name is not None and not self.name.strip():
            raise ValueError("Plot name must not be blank.")
        if "geometry_geojson" in self.model_fields_set and self.geometry_geojson is None:
            raise ValueError("geometry_geojson cannot be cleared.")
        return self


class FarmOperationCreateRequest(BaseModel):
    """Structured field event with explicit quantity semantics."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["IRRIGATION", "OBSERVED_RAINFALL", "FIELD_OBSERVATION"]
    client_operation_id: UUID | None = None
    occurred_at: datetime
    quantity_basis: Literal["MEASURED", "ESTIMATED", "NOT_QUANTIFIED"] | None = None
    water_depth_mm: float | None = Field(default=None, gt=0, le=10000)
    source_reference: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_operation_semantics(self):
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone offset.")
        if self.type == "OBSERVED_RAINFALL":
            if self.quantity_basis not in {"MEASURED", "ESTIMATED"}:
                raise ValueError("Observed rainfall requires MEASURED or ESTIMATED quantity_basis.")
            if self.water_depth_mm is None or self.water_depth_mm > 1000:
                raise ValueError("Observed rainfall depth must be within (0, 1000] mm.")
        elif self.type == "IRRIGATION":
            if self.water_depth_mm is None:
                if self.quantity_basis != "NOT_QUANTIFIED":
                    raise ValueError("Unquantified irrigation requires NOT_QUANTIFIED quantity_basis.")
            elif self.quantity_basis not in {"MEASURED", "ESTIMATED"}:
                raise ValueError("Quantified irrigation requires MEASURED or ESTIMATED quantity_basis.")
        return self


class SavedFarmAssessmentRequest(BaseModel):
    """Run evidence evaluation against an already persisted farm and plot."""

    model_config = ConfigDict(extra="forbid")

    assessment_date: date
    forecast_days: int = Field(default=7, ge=1, le=7)
    water_balance: dict[str, Any] | None = None


class EvidenceCollectionRequest(BaseModel):
    """Collect and persist evidence without requiring a crop classification."""

    model_config = ConfigDict(extra="forbid")

    assessment_date: date
    forecast_days: int = Field(default=7, ge=1, le=7)


class EvidenceRefreshBatchRequest(BaseModel):
    """Bounded internal scheduler request; dry_run never claims or changes farm data."""

    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=5, ge=1, le=10)
    min_interval_hours: int = Field(default=24, ge=1, le=168)
    dry_run: bool = False


class FarmEvidenceEvaluationRequest(FarmEvidenceIngestionRequest):
    """Collect and assess evidence in one protected request."""

    operations: list[dict[str, Any]] = Field(default_factory=list)
    water_balance: dict[str, Any] | None = None


class FarmEvidenceAssessmentRequest(BaseModel):
    """Normalized multi-source evidence for one farm and local assessment date."""

    model_config = ConfigDict(extra="forbid")

    farm: dict[str, Any]
    assessment_date: date
    weather: dict[str, Any] | None = None
    water_balance: dict[str, Any] | None = None
    operations: list[dict[str, Any]] = Field(default_factory=list)
    sentinel2: dict[str, Any] | None = None
    wapor: dict[str, Any] | None = None
    calendar: dict[str, Any] | None = None
    soilgrids: dict[str, Any] | None = None
    terrain: dict[str, Any] | None = None
    historical_weather: dict[str, Any] | None = None

class WeatherHazardAssessmentRequest(BaseModel):
    """Source-backed weather hazard screening for a crop and region."""

    model_config = ConfigDict(extra="forbid")

    crop_code: str = Field(min_length=1, max_length=64)
    region_code: str = Field(min_length=1, max_length=64)
    weather: dict[str, Any]
    threshold_rules: list[dict[str, Any]] = Field(default_factory=list, max_length=100)


class SrtmCatchmentRequest(BaseModel):
    """Server-side NASA DEM processing request; no client filesystem paths."""

    model_config = ConfigDict(extra="forbid")

    analysis_bbox_wgs84: list[float] = Field(min_length=4, max_length=4)
    outlet_wgs84: list[float] = Field(min_length=2, max_length=2)
    target_crs: str | None = Field(default=None, min_length=5, max_length=64)
    channel_threshold_km2: float = Field(gt=0, le=100000)
    max_snap_distance_m: float = Field(default=300, gt=0, le=5000)

    @model_validator(mode="after")
    def validate_geography(self):
        west, south, east, north = self.analysis_bbox_wgs84
        lon, lat = self.outlet_wgs84
        if not all(math.isfinite(v) for v in self.analysis_bbox_wgs84 + self.outlet_wgs84):
            raise ValueError("Coordinates must be finite.")
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("analysis_bbox_wgs84 must be a non-empty WGS84 bbox.")
        if (east - west) * (north - south) > 25:
            raise ValueError("Catchment bbox is too large; split the request.")
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("outlet_wgs84 must be WGS84 longitude/latitude.")
        return self


class FlashFloodScreenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intervals: list[dict[str, Any]] = Field(min_length=1, max_length=20000)
    rainfall_source: dict[str, Any]
    catchment: dict[str, Any]
    trigger_rule: dict[str, Any] | None = None


class ImergBasinAggregationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    basin_geometry: dict[str, Any]
    catchment_id: str = Field(min_length=1, max_length=128)
    target_start: datetime
    run_type: str = Field(default="FINAL", pattern="^(EARLY|LATE|FINAL)$")
    max_lag_hours: float = Field(default=0, ge=0, le=48)


class GraphiolaContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[dict[str, Any]] = Field(min_length=1, max_length=400)
    region_code: str = Field(min_length=1, max_length=64)
    cultivar_name: str | None = Field(default=None, max_length=100)
    tree_age_years: float | None = Field(default=None, ge=0, le=200)
    source: dict[str, Any]


class RedPalmWeevilSurveillanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class YemenAgronomicReferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop_code: str = Field(min_length=1, max_length=64)
    region_code: str = Field(min_length=1, max_length=128)
    season_code: str = Field(min_length=1, max_length=128)
    cultivar_scope: str | None = Field(default=None, max_length=128)


class BactroceraSurveillanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop_code: str = Field(min_length=1, max_length=32)
    region_code: str = Field(min_length=1, max_length=64)
    observed_on: str = Field(min_length=10, max_length=10)
    trap_capture_count: int = Field(ge=0, le=1000000)
    species_identified: bool
    source_reference: str = Field(min_length=1, max_length=512)
    fruit_ripening_observed: bool | None = None


class CoffeeBerryMothDifferentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region_code: str = Field(min_length=1, max_length=64)
    local_symptom_label: str = Field(min_length=1, max_length=64)
    verified_cause: str | None = Field(default=None, max_length=128)
    source_reference: str = Field(min_length=1, max_length=512)


class SorghumEarlyPestSurveillanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region_code: str = Field(min_length=1, max_length=64)
    days_after_sowing: int = Field(ge=0, le=180)
    observed_species: str | None = Field(default=None, max_length=128)
    field_observation_reference: str | None = Field(default=None, max_length=512)


class PilotLoginRequest(BaseModel):
    """Single-owner login for the independent pilot; no public registration."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=12, max_length=1024)


_bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="RootPulseBearer",
    description=(
        "Paste only the raw access_token value. Swagger UI adds the Bearer prefix automatically."
    ),
)


def authenticate(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer_scheme),
) -> None:
    """Authenticate service calls or bind a verified pilot JWT subject to this request.

    Rejections are classified in logs without ever recording credentials, JWTs,
    usernames, or configured secrets. This makes deployment/authentication
    failures diagnosable while keeping the public response deliberately generic.
    """
    request.state.user_subject = None
    expected_token = os.getenv("ROOTPULSE_API_TOKEN", "").strip()
    pilot_configured = pilot_auth_configured()
    authorization_header = request.headers.get("authorization", "")
    supplied = (
        credentials.credentials.strip()
        if credentials is not None and credentials.scheme.lower() == "bearer"
        else ""
    )
    # Swagger UI's HTTP Bearer dialog expects the raw JWT and adds the
    # "Bearer " scheme itself. Some clients/users paste the scheme as well,
    # producing "Bearer Bearer <JWT>". Normalize exactly one duplicated
    # scheme so this harmless formatting mistake does not invalidate a good
    # signed token. Never relax JWT signature, issuer, audience, expiry or
    # subject validation.
    if supplied[:7].lower() == "bearer ":
        supplied = supplied[7:].strip()
    request_id = getattr(request.state, "request_id", "unavailable")

    # A service token authenticates server-to-server access, never a farmer identity.
    if supplied and expected_token and hmac.compare_digest(supplied, expected_token):
        request.state.auth_kind = "service"
        return

    rejection_reason = "missing_bearer"
    if authorization_header and not supplied:
        rejection_reason = "unsupported_authorization_scheme"
    elif supplied and not pilot_configured:
        rejection_reason = "pilot_auth_not_configured"
    elif supplied and pilot_configured:
        try:
            claims = verify_access_token(
                supplied, os.getenv("ROOTPULSE_PILOT_JWT_SECRET", "")
            )
        except PilotAuthError as exc:
            # PilotAuthError messages are fixed validation descriptions; never log
            # the supplied token or any decoded claim values.
            rejection_reason = "pilot_jwt_rejected"
            logger.warning(
                "Authentication rejected request_id=%s path=%s reason=%s validation=%s",
                request_id, request.url.path, rejection_reason, str(exc),
            )
        else:
            configured_username = os.getenv("ROOTPULSE_PILOT_USERNAME", "").strip()
            subject = claims.get("sub")
            if isinstance(subject, str) and hmac.compare_digest(
                subject.encode("utf-8"), configured_username.encode("utf-8")
            ):
                request.state.user_subject = subject
                request.state.auth_kind = "pilot_user"
                return
            rejection_reason = "pilot_subject_mismatch"
            logger.warning(
                "Authentication rejected request_id=%s path=%s reason=%s",
                request_id, request.url.path, rejection_reason,
            )

    if not expected_token and not pilot_configured:
        production = os.getenv("APP_ENV", "").strip().lower() == "production"
        allow_dev = os.getenv(
            "ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", ""
        ).strip().lower() in {"1", "true", "yes"}
        if not production and allow_dev:
            request.state.auth_kind = "development"
            return
        logger.error(
            "Authentication unavailable request_id=%s path=%s reason=auth_not_configured",
            request_id, request.url.path,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured.",
        )

    if rejection_reason in {"missing_bearer", "unsupported_authorization_scheme"}:
        logger.warning(
            "Authentication rejected request_id=%s path=%s reason=%s",
            request_id, request.url.path, rejection_reason,
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid Bearer token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_farmer_subject(request: Request) -> str:
    """Only a verified end-user JWT may access owner-scoped farmer records."""
    subject = getattr(request.state, "user_subject", None)
    if not isinstance(subject, str) or not subject.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A verified farmer user session is required for persistent farm records.",
        )
    return subject


_LOGIN_ATTEMPTS: dict[str, list[float]] = {}
_LOGIN_ATTEMPTS_LOCK = threading.Lock()
_LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_MAX_FAILURES = 5


def _login_is_rate_limited(client_key: str, *, now: float | None = None) -> bool:
    current = time.monotonic() if now is None else now
    with _LOGIN_ATTEMPTS_LOCK:
        failures = [
            value for value in _LOGIN_ATTEMPTS.get(client_key, [])
            if current - value < _LOGIN_WINDOW_SECONDS
        ]
        if failures:
            _LOGIN_ATTEMPTS[client_key] = failures
        else:
            _LOGIN_ATTEMPTS.pop(client_key, None)
        return len(failures) >= _LOGIN_MAX_FAILURES


def _record_login_failure(client_key: str, *, now: float | None = None) -> None:
    current = __import__("time").monotonic() if now is None else now
    with _LOGIN_ATTEMPTS_LOCK:
        failures = [
            value for value in _LOGIN_ATTEMPTS.get(client_key, [])
            if current - value < _LOGIN_WINDOW_SECONDS
        ]
        failures.append(current)
        _LOGIN_ATTEMPTS[client_key] = failures
        if len(_LOGIN_ATTEMPTS) > 1000:
            for key in list(_LOGIN_ATTEMPTS)[:250]:
                _LOGIN_ATTEMPTS.pop(key, None)


@app.post(
    "/api/rootpulse/v1/auth/token",
    tags=["pilot-auth"],
    include_in_schema=True,
)
async def issue_pilot_session(payload: PilotLoginRequest, request: Request):
    """Issue a short-lived user token for the private independent pilot."""
    if not pilot_auth_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Independent pilot authentication is not configured.",
        )
    client_key = request.client.host if request.client else "unknown"
    if _login_is_rate_limited(client_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed pilot login attempts. Try again later.",
            headers={"Retry-After": str(_LOGIN_WINDOW_SECONDS)},
        )
    configured_username = os.getenv("ROOTPULSE_PILOT_USERNAME", "").strip()
    configured_hash = os.getenv("ROOTPULSE_PILOT_PASSWORD_HASH", "").strip()
    username_ok = hmac.compare_digest(payload.username.strip().encode("utf-8"), configured_username.encode("utf-8"))
    password_ok = verify_password(payload.password, configured_hash)
    if not (username_ok and password_ok):
        _record_login_failure(client_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid pilot username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    with _LOGIN_ATTEMPTS_LOCK:
        _LOGIN_ATTEMPTS.pop(client_key, None)
    try:
        token = issue_access_token(
            configured_username,
            os.getenv("ROOTPULSE_PILOT_JWT_SECRET", ""),
        )
    except PilotAuthError as exc:
        logger.error("Pilot token issuance is misconfigured: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Independent pilot authentication is not configured correctly.",
        ) from exc
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": 1800,
        "scope": "rootpulse:pilot",
    }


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
        "pilot_authentication_configured": pilot_auth_configured(),
        "effective_rainfall_calculated": False,
        "provider_cache": provider_cache_status(),
        "timestamp_utc": datetime.now(
            timezone.utc
        ).isoformat(),
    }


@app.get(
    "/readyz",
    tags=["operations"],
)
async def readiness_check():
    """Report whether persistent farmer records are ready without exposing credentials."""
    readiness = await run_in_threadpool(farmer_database_readiness)
    if not readiness["ready"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "Persistent farmer database is not ready.",
                "readiness": readiness,
            },
        )
    return {
        "status": "ready",
        "checks": {"farmer_database": readiness},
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
                "lineage": "ERA5; pinned model",
                "role": "independent gridded weather comparison",
                "substitution_allowed": False,
            },
            {
                "id": "open_meteo_ecmwf_ifs_historical_forecast",
                "provider": "Open-Meteo / ECMWF",
                "dataset": "Historical Forecast API",
                "lineage": "ECMWF IFS 0.4 degree; fixed model selection; archive from 2022-11-07",
                "role": "recent archived operational forecast-model output for model disagreement analysis",
                "evidence_class": "MODEL_ESTIMATE",
                "not_field_measurement": True,
                "substitution_allowed": False,
            },
            {
                "id": "open_meteo_era5_seamless_reanalysis",
                "provider": "Open-Meteo / ECMWF",
                "dataset": "ERA5-Seamless historical weather reanalysis (ERA5 + ERA5-Land)",
                "lineage": "ERA5-Seamless; fixed model selection; variable-dependent ERA5/ERA5-Land grids",
                "role": "historical gridded meteorological evidence and climate context",
                "evidence_class": "MODEL_ESTIMATE",
                "not_field_measurement": True,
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


@app.get(
    "/v1/data-sources",
    tags=["metadata"],
)
async def get_data_source_catalog(
    domain: str | None = None,
    status_filter: str | None = None,
):
    """Return the public data-source registry and explicit integration status.

    This metadata endpoint does not fetch provider data or expose credentials.
    """
    try:
        catalog = load_data_source_catalog()
        sources = list_data_sources(domain=domain, status=status_filter)
    except DataSourceCatalogError as exc:
        logger.exception("Data-source registry validation failed.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The data-source catalogue is temporarily unavailable.",
        ) from exc

    return {
        "catalog_id": catalog["catalog_id"],
        "schema_version": catalog["schema_version"],
        "updated_at": catalog["updated_at"],
        "source_count": len(sources),
        "filters": {"domain": domain, "status": status_filter},
        "sources": sources,
        "policy": catalog["policy"],
        "status_definitions": SOURCE_STATUS_DEFINITIONS,
    }


@app.patch("/v1/farms/{farm_id}", tags=["farms"], dependencies=[Depends(authenticate)])
async def update_farmer_farm(farm_id: UUID, payload: FarmUpdateRequest, request: Request):
    owner = require_farmer_subject(request)
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("name") is not None:
        updates["name"] = updates["name"].strip()
    try:
        row = await run_in_threadpool(update_farm, owner, farm_id, updates)
        return {"data": row, "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/v1/farms/{farm_id}", tags=["farms"], dependencies=[Depends(authenticate)])
async def archive_farmer_farm(farm_id: UUID, request: Request):
    owner = require_farmer_subject(request)
    try:
        await run_in_threadpool(archive_farm, owner, farm_id)
        return {"farm_id": str(farm_id), "archived": True, "history_retained": True}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.patch(
    "/v1/farms/{farm_id}/plots/{plot_id}",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def update_farmer_plot(
    farm_id: UUID, plot_id: UUID, payload: PlotUpdateRequest, request: Request,
):
    owner = require_farmer_subject(request)
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("name") is not None:
        updates["name"] = updates["name"].strip()
    try:
        row = await run_in_threadpool(update_plot, owner, farm_id, plot_id, updates)
        return {"data": row, "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete(
    "/v1/farms/{farm_id}/plots/{plot_id}",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def archive_farmer_plot(farm_id: UUID, plot_id: UUID, request: Request):
    owner = require_farmer_subject(request)
    try:
        await run_in_threadpool(archive_plot, owner, farm_id, plot_id)
        return {"plot_id": str(plot_id), "archived": True, "history_retained": True}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.post("/v1/farms/{farm_id}/operations", tags=["farms"], dependencies=[Depends(authenticate)])
async def create_farmer_operation(
    farm_id: UUID, payload: FarmOperationCreateRequest, request: Request,
    plot_id: UUID | None = None,
):
    """Persist one owner-scoped, timestamped field operation."""
    owner = require_farmer_subject(request)
    operation_payload = {
        "quantity_basis": payload.quantity_basis,
        "water_depth_mm": payload.water_depth_mm,
        "source_reference": payload.source_reference,
        "notes": payload.notes,
    }
    try:
        row = await run_in_threadpool(
            create_operation, owner, farm_id, plot_id=plot_id,
            operation_type=payload.type, occurred_at=payload.occurred_at,
            payload=operation_payload, client_operation_id=payload.client_operation_id,
        )
        return {"data": row, "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm or plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FarmRecordConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/farms/{farm_id}/operations", tags=["farms"], dependencies=[Depends(authenticate)])
async def get_farmer_operations(farm_id: UUID, request: Request):
    owner = require_farmer_subject(request)
    try:
        rows = await run_in_threadpool(list_operations, owner, farm_id)
        return {"data": rows, "count": len(rows), "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


def _evidence_source_statuses(result: dict[str, Any]) -> dict[str, str]:
    sources = result.get("sources") if isinstance(result, dict) else None
    if not isinstance(sources, dict):
        return {}
    return {
        str(key): str(value.get("status", "UNKNOWN"))
        for key, value in sources.items()
        if isinstance(value, dict)
    }


def _evidence_snapshot_status(source_statuses: dict[str, str]) -> str:
    if not source_statuses:
        return "FAILED"
    usable = {"AVAILABLE", "PARTIAL"}
    usable_count = sum(1 for value in source_statuses.values() if value in usable)
    if usable_count == len(source_statuses) and all(
        value == "AVAILABLE" for value in source_statuses.values()
    ):
        return "COMPLETE"
    return "PARTIAL" if usable_count else "FAILED"


def _saved_plot_evidence_context(
    farm: dict[str, Any], plot: dict[str, Any]
) -> dict[str, Any]:
    planting_date = plot.get("planting_date")
    return {
        "farm_id": str(farm["farm_id"]),
        "latitude": farm["latitude"],
        "longitude": farm["longitude"],
        "timezone": farm.get("timezone"),
        "crop_code": plot.get("crop_code"),
        "planting_date_iso": planting_date.isoformat() if planting_date else None,
        "geometry": plot.get("geometry_geojson"),
    }


@app.post(
    "/v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def evaluate_saved_farmer_plot(
    farm_id: UUID, plot_id: UUID, payload: SavedFarmAssessmentRequest,
    request: Request,
):
    """Collect, evaluate and persist a dated assessment from saved farmer records."""
    owner = require_farmer_subject(request)
    request_id = get_request_id(request)
    try:
        farm, plot = await run_in_threadpool(
            lambda: (get_farm(owner, farm_id), get_plot(owner, farm_id, plot_id))
        )
        if farm["latitude"] is None or farm["longitude"] is None:
            raise HTTPException(status_code=422, detail={
                "request_id": request_id,
                "error": "FARM_LOCATION_REQUIRED",
                "detail": "Save the farm's actual location before assessment.",
                "field": "farm.latitude, farm.longitude",
            })
        if not farm["timezone"]:
            raise HTTPException(status_code=422, detail={
                "request_id": request_id,
                "error": "FARM_TIMEZONE_REQUIRED",
                "detail": "The farm timezone is missing. Set the farm timezone before assessment.",
                "field": "farm.timezone",
            })
        if not plot["crop_code"]:
            raise HTTPException(status_code=422, detail={
                "request_id": request_id,
                "error": "PLOT_CROP_REQUIRED",
                "detail": "Select a crop for this plot before crop assessment.",
                "field": "plot.crop_code",
            })

        operations = await run_in_threadpool(list_operations, owner, farm_id)
        water_balance = dict(payload.water_balance or {})
        supplied_plot = water_balance.get("plot_id")
        if supplied_plot not in (None, str(plot_id)):
            raise HTTPException(status_code=422, detail="water_balance plot_id does not match the selected plot.")
        # Bind operation replay to this persisted plot even when no prior
        # water-balance state is supplied; otherwise plot-specific events
        # would be excluded by the evaluator's farm-wide default.
        water_balance["plot_id"] = str(plot_id)

        farm_context = {
            "farm_id": str(farm_id),
            "latitude": farm["latitude"],
            "longitude": farm["longitude"],
            "timezone": farm["timezone"],
            "crop_code": plot["crop_code"],
            "planting_date_iso": plot["planting_date"].isoformat() if plot["planting_date"] else None,
            "geometry": plot["geometry_geojson"],
        }
        result = await run_in_threadpool(
            evaluate_farm_evidence, farm_context, payload.assessment_date,
            payload.forecast_days, operations=operations, water_balance=water_balance,
        )
        assessment_status = "COMPLETE" if result.get("assessment_status") == "COMPLETED" else "PARTIAL"
        collection = result.get("collection") if isinstance(result.get("collection"), dict) else {}
        sources = collection.get("sources") if isinstance(collection.get("sources"), dict) else {}
        provenance = {
            "assessment_mapping": result.get("assessment_mapping") or {},
            "source_statuses": {
                key: value.get("status") for key, value in sources.items()
                if isinstance(value, dict)
            },
            "assessment_status": result.get("assessment_status"),
            "operational_recommendation_allowed": False,
        }
        saved = await run_in_threadpool(
            create_assessment, owner, farm_id, plot_id,
            assessment_date=payload.assessment_date, status=assessment_status,
            request_id=request_id, result=result, provenance=provenance,
        )
        return {
            "request_id": request_id,
            "assessment_id": str(saved["assessment_id"]),
            "status": assessment_status,
            "data": result,
            "operational_recommendation_allowed": False,
            "persistence": "POSTGRESQL",
        }
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm or plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except (FarmEvidenceCollectionError, FarmEvidenceEvaluationError, FarmEvidenceAssessmentError) as exc:
        raise HTTPException(status_code=422, detail={"request_id": request_id, "error": "farm_assessment_failed", "detail": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/v1/farms/{farm_id}/plots/{plot_id}/evidence/collect",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def collect_saved_plot_evidence(
    farm_id: UUID,
    plot_id: UUID,
    payload: EvidenceCollectionRequest,
    request: Request,
):
    """Collect and persist crop-independent evidence for one owner-scoped plot."""
    owner = require_farmer_subject(request)
    request_id = get_request_id(request)
    try:
        farm, plot = await run_in_threadpool(
            lambda: (get_farm(owner, farm_id), get_plot(owner, farm_id, plot_id))
        )
        if farm["latitude"] is None or farm["longitude"] is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "request_id": request_id,
                    "error": "FARM_LOCATION_REQUIRED",
                    "detail": "Save the farm's actual location before evidence collection.",
                    "field": "farm.latitude, farm.longitude",
                },
            )
        snapshot = await run_in_threadpool(
            start_evidence_snapshot,
            owner,
            farm_id,
            plot_id,
            assessment_date=payload.assessment_date,
            trigger_type="ON_DEMAND",
            request_id=request_id,
        )
        try:
            result = await run_in_threadpool(
                collect_farm_evidence,
                _saved_plot_evidence_context(farm, plot),
                payload.assessment_date,
                payload.forecast_days,
            )
            source_statuses = _evidence_source_statuses(result)
            snapshot_status = _evidence_snapshot_status(source_statuses)
            saved = await run_in_threadpool(
                complete_evidence_snapshot,
                owner,
                snapshot["snapshot_id"],
                status=snapshot_status,
                result=result,
                source_statuses=source_statuses,
            )
        except Exception as collection_error:
            error_code = "".join(
                character if character.isascii() and (character.isupper() or character.isdigit())
                else "_"
                for character in type(collection_error).__name__.upper()
            )[:80]
            await run_in_threadpool(
                complete_evidence_snapshot,
                owner,
                snapshot["snapshot_id"],
                status="FAILED",
                result={},
                source_statuses={"_collection": "FAILED"},
                error_code=error_code or "COLLECTION_FAILED",
            )
            raise
        return {
            "request_id": request_id,
            "snapshot_id": str(saved["snapshot_id"]),
            "status": saved["status"],
            "assessment_date": payload.assessment_date.isoformat(),
            "source_statuses": source_statuses,
            "data": result,
            "operational_recommendation_allowed": False,
            "persistence": "POSTGRESQL",
        }
    except FarmRecordConflict as exc:
        raise HTTPException(status_code=409, detail="Evidence collection is already running for this plot.") from exc
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm or plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except FarmEvidenceCollectionError as exc:
        raise HTTPException(
            status_code=422,
            detail={"request_id": request_id, "error": "farm_evidence_collection_failed"},
        ) from exc


@app.get(
    "/v1/farms/{farm_id}/plots/{plot_id}/evidence",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def get_saved_plot_evidence_history(
    farm_id: UUID,
    plot_id: UUID,
    request: Request,
    limit: int = 20,
):
    """Return bounded owner-scoped evidence history and per-source states."""
    owner = require_farmer_subject(request)
    try:
        rows = await run_in_threadpool(
            list_evidence_snapshots, owner, farm_id, plot_id, limit=limit
        )
        data = [{
            "snapshot_id": str(row["snapshot_id"]),
            "assessment_date": row["assessment_date"].isoformat(),
            "trigger_type": row["trigger_type"],
            "status": row["status"],
            "source_statuses": row["source_statuses"],
            "error_code": row["error_code"],
            "started_at": row["started_at"].isoformat(),
            "completed_at": row["completed_at"].isoformat() if row["completed_at"] else None,
        } for row in rows]
        return {"data": data, "count": len(data), "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm or plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/v1/farms/{farm_id}/plots/{plot_id}/evidence/{snapshot_id}",
    tags=["farms"], dependencies=[Depends(authenticate)],
)
async def get_saved_plot_evidence_snapshot(
    farm_id: UUID,
    plot_id: UUID,
    snapshot_id: UUID,
    request: Request,
):
    """Return one complete evidence snapshot within the authenticated owner scope."""
    owner = require_farmer_subject(request)
    try:
        row = await run_in_threadpool(
            get_evidence_snapshot, owner, farm_id, plot_id, snapshot_id
        )
        return {
            "data": {
                "snapshot_id": str(row["snapshot_id"]),
                "farm_id": str(row["farm_id"]),
                "plot_id": str(row["plot_id"]),
                "assessment_date": row["assessment_date"].isoformat(),
                "trigger_type": row["trigger_type"],
                "status": row["status"],
                "result": row["result"],
                "source_statuses": row["source_statuses"],
                "error_code": row["error_code"],
                "started_at": row["started_at"].isoformat(),
                "completed_at": row["completed_at"].isoformat() if row["completed_at"] else None,
            },
            "persistence": "POSTGRESQL",
        }
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Evidence snapshot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.post(
    "/internal/jobs/farm-evidence-refresh",
    include_in_schema=False,
)
async def scheduled_farm_evidence_refresh(
    payload: EvidenceRefreshBatchRequest,
    request: Request,
):
    """Run a bounded service-to-service refresh; the scheduler secret is never returned."""
    expected = os.getenv("ROOTPULSE_SCHEDULER_TOKEN", "").strip()
    provided = request.headers.get("x-rootpulse-scheduler-token", "")
    if len(expected) < 32:
        raise HTTPException(status_code=503, detail="Evidence scheduler is not configured.")
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid scheduler authorization.")
    if payload.dry_run:
        try:
            eligible_due_count = await run_in_threadpool(
                count_due_evidence_refresh_targets,
                min_interval_hours=payload.min_interval_hours,
            )
        except FarmStoreNotConfigured as exc:
            raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
        except FarmStoreUnavailable as exc:
            raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
        return {
            "status": "preview",
            "eligible_due_count": eligible_due_count,
            "limit": payload.limit,
            "min_interval_hours": payload.min_interval_hours,
            "no_targets_claimed": True,
            "no_snapshots_created": True,
            "no_evidence_collected": True,
            "operational_recommendation_allowed": False,
        }
    try:
        targets = await run_in_threadpool(
            claim_due_evidence_refresh_targets,
            limit=payload.limit,
            min_interval_hours=payload.min_interval_hours,
        )
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    outcomes = []
    for target in targets:
        owner = target["owner_subject"]
        snapshot_id = target["snapshot_id"]
        assessment_date = target["assessment_date"]
        farm_context = {
            "farm_id": str(target["farm_id"]),
            "latitude": target["latitude"],
            "longitude": target["longitude"],
            "timezone": target.get("timezone"),
            "crop_code": target.get("crop_code"),
            "planting_date_iso": (
                target["planting_date"].isoformat()
                if target.get("planting_date") else None
            ),
            "geometry": target.get("geometry_geojson"),
        }
        try:
            result = await run_in_threadpool(
                collect_farm_evidence, farm_context, assessment_date, 7
            )
            source_statuses = _evidence_source_statuses(result)
            snapshot_status = _evidence_snapshot_status(source_statuses)
            await run_in_threadpool(
                complete_evidence_snapshot,
                owner,
                snapshot_id,
                status=snapshot_status,
                result=result,
                source_statuses=source_statuses,
            )
            outcomes.append({
                "snapshot_id": str(snapshot_id),
                "status": snapshot_status,
                "source_count": len(source_statuses),
            })
        except Exception as refresh_error:
            error_code = "".join(
                character if character.isascii() and (character.isupper() or character.isdigit())
                else "_"
                for character in type(refresh_error).__name__.upper()
            )[:80]
            try:
                await run_in_threadpool(
                    complete_evidence_snapshot,
                    owner,
                    snapshot_id,
                    status="FAILED",
                    result={},
                    source_statuses={"_collection": "FAILED"},
                    error_code=error_code or "COLLECTION_FAILED",
                )
            except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound) as store_error:
                raise HTTPException(
                    status_code=503,
                    detail="Could not persist scheduled evidence refresh status.",
                ) from store_error
            outcomes.append({
                "snapshot_id": str(snapshot_id),
                "status": "FAILED",
                "error_code": error_code or "COLLECTION_FAILED",
            })
    return {
        "status": "completed",
        "claimed": len(targets),
        "outcomes": outcomes,
        "operational_recommendation_allowed": False,
    }


@app.get(
    "/v1/farms/{farm_id}/plots/{plot_id}/intelligence",
    tags=["farms"],
    dependencies=[Depends(authenticate)],
)
async def get_saved_plot_intelligence(
    farm_id: UUID,
    plot_id: UUID,
    request: Request,
    limit: int = 20,
):
    """Build descriptive parcel intelligence from persisted, owner-scoped evidence only.

    This read endpoint does not collect providers, invoke the scheduler, or mutate
    farm records. Missing or insufficient history remains NOT_ASSESSED.
    """
    owner = require_farmer_subject(request)
    try:
        farm, plot = await run_in_threadpool(
            lambda: (get_farm(owner, farm_id), get_plot(owner, farm_id, plot_id))
        )
        try:
            farm_timezone = ZoneInfo(str(farm.get("timezone") or "UTC"))
        except (ZoneInfoNotFoundError, TypeError, ValueError):
            farm_timezone = timezone.utc
        as_of_date = datetime.now(farm_timezone).date()
        snapshots = await run_in_threadpool(
            list_evidence_snapshots,
            owner,
            farm_id,
            plot_id,
            limit=limit,
        )
        assessments = await run_in_threadpool(
            list_assessments,
            owner,
            farm_id,
            plot_id,
            limit=50,
        )
        operations = await run_in_threadpool(list_operations, owner, farm_id)
        result = await run_in_threadpool(
            build_parcel_intelligence,
            farm=farm,
            plot=plot,
            snapshots=snapshots,
            assessments=assessments,
            as_of_date=as_of_date,
            operations=operations,
        )
        return {
            "data": result,
            "persistence": "POSTGRESQL",
            "source": "PERSISTED_EVIDENCE_AND_ASSESSMENTS",
            "live_collection_performed": False,
            "operational_recommendation_allowed": False,
        }
    except FarmRecordNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail="Farm or plot was not found or is not owned by this user.",
        ) from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail="Persistent farm database is not configured.",
        ) from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Persistent farm database is unavailable.",
        ) from exc
    except (ParcelIntelligenceError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "parcel_intelligence_rejected",
                "detail": str(exc),
            },
        ) from exc


@app.get("/v1/farms/{farm_id}/assessments", tags=["farms"], dependencies=[Depends(authenticate)])
async def get_farmer_assessments(
    farm_id: UUID, request: Request, plot_id: UUID | None = None,
):
    owner = require_farmer_subject(request)
    try:
        rows = await run_in_threadpool(list_assessments, owner, farm_id, plot_id)
        return {"data": rows, "count": len(rows), "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm or plot was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.post("/v1/farms", tags=["farms"], dependencies=[Depends(authenticate)])
async def create_farmer_farm(payload: FarmCreateRequest, request: Request):
    """Persist a farm under the subject established by a verified pilot JWT."""
    owner = require_farmer_subject(request)
    try:
        farm = await run_in_threadpool(
            create_farm, owner, name=payload.name.strip(),
            latitude=payload.latitude, longitude=payload.longitude,
            timezone=payload.timezone, client_farm_id=payload.client_farm_id,
        )
        return {"data": farm, "persistence": "POSTGRESQL"}
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc
    except FarmRecordConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/farms", tags=["farms"], dependencies=[Depends(authenticate)])
async def get_farmer_farms(request: Request):
    """List only farms owned by the verified pilot JWT subject."""
    owner = require_farmer_subject(request)
    try:
        rows = await run_in_threadpool(list_farms, owner)
        return {"data": rows, "count": len(rows), "persistence": "POSTGRESQL"}
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.post("/v1/farms/{farm_id}/plots", tags=["farms"], dependencies=[Depends(authenticate)])
async def create_farmer_plot(farm_id: UUID, payload: PlotCreateRequest, request: Request):
    """Persist a validated WGS84 plot under an owned farm."""
    owner = require_farmer_subject(request)
    try:
        plot = await run_in_threadpool(
            create_plot, owner, farm_id, name=payload.name.strip(),
            geometry_geojson=payload.geometry_geojson, crop_code=payload.crop_code,
            planting_date=payload.planting_date, area_m2=payload.area_m2,
            client_plot_id=payload.client_plot_id,
        )
        return {"data": plot, "persistence": "POSTGRESQL"}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.get("/v1/farms/{farm_id}/plots", tags=["farms"], dependencies=[Depends(authenticate)])
async def get_farmer_plots(farm_id: UUID, request: Request):
    """List plots only when the requested farm belongs to the verified user."""
    owner = require_farmer_subject(request)
    try:
        rows = await run_in_threadpool(list_plots, owner, farm_id)
        return {"data": rows, "count": len(rows), "persistence": "POSTGRESQL"}
    except FarmRecordNotFound as exc:
        raise HTTPException(status_code=404, detail="Farm was not found or is not owned by this user.") from exc
    except FarmStoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is not configured.") from exc
    except FarmStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail="Persistent farm database is unavailable.") from exc


@app.post(
    "/v1/agronomy/farm-evidence/collect",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def collect_farm_evidence_endpoint(
    payload: FarmEvidenceIngestionRequest,
    request: Request,
):
    """Fetch weather and satellite evidence for the supplied farm context without persisting it."""
    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            collect_farm_evidence,
            payload.farm.model_dump(mode="json"),
            payload.assessment_date,
            payload.forecast_days,
        )
    except FarmEvidenceCollectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_farm_evidence_context",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "operational_recommendation_allowed": False,
    }


@app.post(
    "/v1/agronomy/farm-evidence/evaluate",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def evaluate_farm_evidence_endpoint(
    payload: FarmEvidenceEvaluationRequest,
    request: Request,
):
    """Collect available providers and assess compatible evidence for one saved farm."""
    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            evaluate_farm_evidence,
            payload.farm.model_dump(mode="json"),
            payload.assessment_date,
            payload.forecast_days,
            operations=payload.operations,
            water_balance=payload.water_balance,
        )
    except (
        FarmEvidenceCollectionError,
        FarmEvidenceEvaluationError,
        FarmEvidenceAssessmentError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "farm_evidence_evaluation_failed",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "operational_recommendation_allowed": False,
    }


@app.post(
    "/v1/agronomy/farm-evidence/assess",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_farm_evidence_endpoint(
    payload: FarmEvidenceAssessmentRequest,
    request: Request,
):
    """Assess normalized multi-source evidence for one farm without issuing an irrigation order."""
    request_id = get_request_id(request)
    try:
        result = assess_farm_evidence(payload.model_dump(mode="json"))
    except FarmEvidenceAssessmentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_farm_evidence_assessment",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "operational_recommendation_allowed": False,
    }


@app.get(
    "/v1/earth-observation/wapor/mapsets",
    tags=["earth-observation"],
    dependencies=[Depends(authenticate)],
)
async def list_wapor_mapsets():
    """List publicly available WaPOR v3 mapset metadata."""
    try:
        mapsets = await run_in_threadpool(WaPORV3Client().list_mapsets)
    except WaPORClientError as exc:
        logger.warning("WaPOR mapset discovery failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="تعذر جلب فهرس بيانات WaPOR حالياً.",
        ) from exc
    return {
        "provider": "FAO",
        "dataset": "WaPOR v3",
        "authentication_required_by_provider": False,
        "mapset_count": len(mapsets),
        "mapsets": mapsets,
    }


@app.post(
    "/v1/earth-observation/wapor/summary",
    tags=["earth-observation"],
    dependencies=[Depends(authenticate)],
)
async def summarize_wapor_farm_polygon(
    payload: WaPORPolygonSummaryRequest,
    request: Request,
):
    """Summarize one selected WaPOR raster inside a farmer-confirmed polygon."""
    try:
        result = await run_in_threadpool(
            WaPORV3Client().summarize_polygon,
            payload.mapset_code,
            payload.geometry,
            payload.raster_code,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except WaPORMetadataError as exc:
        logger.warning("WaPOR raster metadata rejected: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="بيانات WaPOR لا تحتوي على وحدات أو معاملات تحويل موثوقة.",
        ) from exc
    except WaPORUnavailableError as exc:
        logger.info("WaPOR data unavailable for requested farm: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="بيانات WaPOR المطلوبة غير متاحة لهذه المزرعة أو الفترة حالياً.",
        ) from exc
    except WaPORClientError as exc:
        logger.warning("WaPOR request failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="تعذر معالجة بيانات WaPOR حالياً.",
        ) from exc

    return {
        "request_id": get_request_id(request),
        "result": result,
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
    search_items_all_pages as search_copernicus_items_all_pages,
)

from sentinel2_pipeline import (
    Sentinel2ProcessingError,
    has_required_sentinel2_assets,
    process_sentinel2_item,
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


class Sentinel2ProcessRequest(BaseModel):
    """Process one best-quality Sentinel-2 L2A scene for a user-drawn AOI."""

    model_config = ConfigDict(extra="forbid")

    intersects: dict
    start_datetime: str = Field(min_length=20, max_length=40)
    end_datetime: str = Field(min_length=20, max_length=40)
    cloud_cover_max: float = Field(default=30, ge=0, le=100)
    minimum_valid_pixels: int = Field(default=25, ge=1, le=100000)


@app.post(
    "/v1/earth-observation/sentinel-2/process",
    tags=["earth-observation"],
    dependencies=[Depends(authenticate)],
)
async def process_sentinel2_scene(
    payload: Sentinel2ProcessRequest,
    request: Request,
):
    """Discover, download, co-register, mask and summarize one Sentinel-2 L2A scene.

    The caller must supply a real farm/plot Polygon or MultiPolygon. A GPS
    point is not accepted as a parcel boundary. The response is a spectral
    summary only and never authorizes irrigation or diagnoses crop disease.
    """
    request_id = get_request_id(request)
    try:
        catalogue = await run_in_threadpool(
            search_copernicus_items,
            payload.intersects,
            payload.start_datetime,
            payload.end_datetime,
            "sentinel-2-l2a",
            50,
            payload.cloud_cover_max,
        )
        candidates = [
            item for item in catalogue["items"]
            if has_required_sentinel2_assets(item)
            and item.get("cloud_cover_percent") is not None
        ]
        if not candidates:
            return {
                "request_id": request_id,
                "source_id": "copernicus_sentinel_2_l2a",
                "status": "NO_PROCESSABLE_SCENE",
                "catalogue_items_found": catalogue["returned_items"],
                "operational_recommendation_allowed": False,
                "instruction": None,
                "detail": "No scene in the requested interval contains all required assets and valid scene cloud metadata.",
            }

        candidates.sort(
            key=lambda item: (
                item["cloud_cover_percent"],
                item["acquired_at"],
            ),
            reverse=False,
        )
        # Prefer the lowest scene-level cloud percentage; among ties prefer
        # the newest acquisition.
        best_cloud = candidates[0]["cloud_cover_percent"]
        best = max(
            (item for item in candidates if item["cloud_cover_percent"] == best_cloud),
            key=lambda item: item["acquired_at"],
        )
        result = await run_in_threadpool(
            process_sentinel2_item,
            best,
            payload.intersects,
            payload.minimum_valid_pixels,
        )
        return {
            "request_id": request_id,
            "source_id": "copernicus_sentinel_2_l2a",
            "catalogue_url": catalogue["catalogue_url"],
            "scene_selection": {
                "policy": "lowest_scene_level_cloud_cover_then_newest_acquisition",
                "candidate_count": len(candidates),
                "scene_cloud_cover_percent": best["cloud_cover_percent"],
            },
            "data": result,
            "operational_recommendation_allowed": False,
            "instruction": None,
            "scientific_note": (
                "NDVI and NDMI are screened surface spectral indicators. "
                "They are not root-zone soil-moisture measurements, crop-disease "
                "diagnoses, or irrigation instructions. A single scene is not "
                "a validated time series or field calibration."
            ),
        }
    except (ValueError, Sentinel2ProcessingError) as exc:
        logger.warning(
            "Sentinel-2 processing rejected request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "sentinel_2_processing_rejected",
                "detail": str(exc),
            },
        ) from exc
    except CopernicusStacError as exc:
        logger.warning(
            "Sentinel-2 catalogue unavailable request_id=%s error=%s",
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


class WeatherForecastRequest(BaseModel):
    """Point forecast request for the RootPulse/Genoua integration."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    forecast_days: int = Field(default=7, ge=1, le=7)

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinates must be finite numbers.")
        return value


@app.post(
    "/v1/weather/forecast",
    tags=["weather"],
    dependencies=[Depends(authenticate)],
)
async def get_weather_forecast(
    payload: WeatherForecastRequest,
    request: Request,
):
    """Return forecast ET0 and raw weather with explicit freshness/provenance."""

    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            get_forecast,
            payload.latitude,
            payload.longitude,
            payload.forecast_days,
        )
        return {
            "request_id": request_id,
            "data": result,
            "scientific_note": (
                "Open-Meteo ET0 and precipitation are forecast estimates. "
                "Raw precipitation is not effective rainfall. Stale cache "
                "responses are explicitly flagged and must not drive "
                "operational irrigation decisions."
            ),
        }
    except (ValueError, WeatherForecastError) as exc:
        logger.warning(
            "Weather forecast unavailable request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=(
                status.HTTP_422_UNPROCESSABLE_ENTITY
                if isinstance(exc, ValueError)
                else status.HTTP_502_BAD_GATEWAY
            ),
            detail={
                "request_id": request_id,
                "error": "invalid_weather_request" if isinstance(exc, ValueError)
                else "weather_provider_unavailable",
                "detail": str(exc),
            },
        ) from exc


class EffectiveRainfallRequest(BaseModel):
    """Monthly-only FAO AGLW estimate; never a daily rainfall conversion."""

    model_config = ConfigDict(extra="forbid")

    raw_precipitation_mm: float = Field(ge=0, le=5000)
    slope_percent: float = Field(ge=0, le=5)
    method: Literal["FAO_AGLW_MONTHLY"] = "FAO_AGLW_MONTHLY"

    @field_validator("raw_precipitation_mm", "slope_percent")
    @classmethod
    def validate_finite_values(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Values must be finite numbers.")
        return value


@app.post(
    "/v1/agronomy/effective-rainfall/monthly",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def calculate_monthly_effective_rainfall(
    payload: EffectiveRainfallRequest,
    request: Request,
):
    """Estimate monthly effective rainfall using the documented FAO method."""

    request_id = get_request_id(request)
    try:
        result = estimate_monthly_effective_rainfall(
            payload.raw_precipitation_mm,
            payload.slope_percent,
            payload.method,
        )
        return {
            "request_id": request_id,
            "data": result,
            "scientific_note": (
                "Monthly empirical estimate only. It is not a daily "
                "root-zone water-balance observation or operational advice."
            ),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_effective_rainfall_request",
                "detail": str(exc),
            },
        ) from exc



class PlotValidationRequest(BaseModel):
    """Stateless validation request for a farm plot before satellite queries."""

    model_config = ConfigDict(extra="forbid")

    farm_id: str = Field(min_length=1, max_length=128)
    plot_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    geometry: dict
    area_hectares: float = Field(gt=0, le=100000)
    crop_code: str = Field(min_length=1, max_length=64)
    cultivar: str = Field(default="", max_length=100)
    planting_date: calendar_date | None = None
    crop_stage_code: str = Field(default="", max_length=64)
    field_capacity: float | None = Field(default=None, ge=0, le=1)
    wilting_point: float | None = Field(default=None, ge=0, le=1)
    soil_parameter_source: str = Field(default="", max_length=500)
    soil_parameter_quality: Literal[
        "UNKNOWN", "USER_ENTERED_UNVERIFIED"
    ] = "UNKNOWN"
    irrigation_efficiency: float | None = Field(default=None, gt=0, le=1)
    flow_rate_m3_per_hour: float | None = Field(default=None, gt=0, le=1000000)

    @model_validator(mode="after")
    def validate_soil_evidence(self):
        if (self.field_capacity is None) != (self.wilting_point is None):
            raise ValueError("Field capacity and wilting point must both be supplied or both be unknown.")
        if self.field_capacity is None:
            if self.soil_parameter_source or self.soil_parameter_quality != "UNKNOWN":
                raise ValueError("Unknown soil values must not carry a measurement source or verified quality.")
        else:
            if self.field_capacity <= self.wilting_point:
                raise ValueError("Field capacity must exceed wilting point.")
            if not self.soil_parameter_source.strip():
                raise ValueError("A source description is required for user-entered soil values.")
            if self.soil_parameter_quality != "USER_ENTERED_UNVERIFIED":
                raise ValueError("User-entered soil values must remain unverified.")
        return self


@app.post(
    "/v1/plots/validate",
    tags=["plots"],
    dependencies=[Depends(authenticate)],
)
async def validate_plot(payload: PlotValidationRequest, request: Request):
    """Validate plot geometry and metadata without persisting farmer data."""

    request_id = get_request_id(request)
    try:
        geometry = validate_plot_geometry(payload.geometry)
        return {
            "request_id": request_id,
            "plot_id": payload.plot_id,
            "farm_id": payload.farm_id,
            "validation_status": "VALIDATED_GEOMETRY_AND_INPUT_SHAPE",
            "geometry": geometry,
            "area_hectares": payload.area_hectares,
            "area_source": "USER_PROVIDED_NOT_GEODESICALLY_VERIFIED",
            "soil_parameter_quality": payload.soil_parameter_quality,
            "operational_recommendation_allowed": False,
            "persistence": "NOT_STORED",
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_plot_geometry_or_metadata",
                "detail": str(exc),
            },
        ) from exc



class DailyIrrigationAdvisoryRequest(BaseModel):
    """Evidence-rich daily FAO-56 root-zone advisory request."""

    model_config = ConfigDict(extra="forbid")

    crop_code: str = Field(min_length=1, max_length=64)
    cultivar: str = Field(default="", max_length=100)
    growth_stage_code: str = Field(min_length=1, max_length=32)
    management_scenario_id: str = Field(default="", max_length=64)
    management_context: dict = Field(default_factory=dict)
    et0_mm_day: float = Field(ge=0, le=25)
    kc: float = Field(ge=0, le=2.5)
    p_at_et0_5: float = Field(ge=0.1, le=0.8)
    field_capacity: float = Field(ge=0, le=1)
    wilting_point: float = Field(ge=0, le=1)
    effective_root_depth_m: float = Field(gt=0, le=5)
    effective_soil_depth_m: float = Field(gt=0, le=10)
    field_area_ha: float = Field(gt=0, le=100000)
    previous_depletion_mm: float = Field(ge=0, le=1000)
    effective_rainfall_mm: float = Field(ge=0, le=500)
    net_irrigation_applied_mm: float = Field(default=0, ge=0, le=500)
    application_efficiency: float = Field(gt=0, le=1)
    infiltration_rate_mm_hour: float = Field(gt=0, le=500)
    application_rate_mm_hour: float = Field(gt=0, le=500)
    total_flow_rate_m3_hour: float | None = Field(default=None, gt=0, le=1000000)
    freshness: str = Field(min_length=1, max_length=32)
    evidence_quality: dict[str, str]
    source_ids: dict[str, str]
    evidence_attestation: dict | None = None

    @field_validator(
        "et0_mm_day", "kc", "p_at_et0_5", "field_capacity",
        "wilting_point", "effective_root_depth_m", "effective_soil_depth_m",
        "field_area_ha", "previous_depletion_mm", "effective_rainfall_mm",
        "net_irrigation_applied_mm", "application_efficiency",
        "infiltration_rate_mm_hour", "application_rate_mm_hour",
    )
    @classmethod
    def validate_finite_advisory_values(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Advisory values must be finite.")
        return value

    @model_validator(mode="after")
    def validate_water_capacity(self):
        if self.field_capacity <= self.wilting_point:
            raise ValueError("field_capacity must exceed wilting_point.")
        if self.effective_root_depth_m > self.effective_soil_depth_m:
            raise ValueError("Effective root depth cannot exceed effective soil depth.")
        return self



@app.post(
    "/v1/agronomy/weather-hazards/assess",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_weather_hazards_endpoint(
    payload: WeatherHazardAssessmentRequest,
    request: Request,
):
    """Screen crop-specific weather hazards using explicit cited thresholds.

    This endpoint does not issue official warnings, flood predictions, disease
    diagnoses, or irrigation instructions.
    """
    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            assess_weather_hazards,
            payload.weather,
            payload.threshold_rules,
            crop_code=payload.crop_code,
            region_code=payload.region_code,
        )
    except WeatherHazardAssessmentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_weather_hazard_assessment",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "operational_recommendation_allowed": False,
    }


@app.post(
    "/v1/hydrology/srtm/catchment/analyze",
    tags=["hydrology"],
    dependencies=[Depends(authenticate)],
)
async def analyze_srtm_catchment_endpoint(
    payload: SrtmCatchmentRequest,
    request: Request,
):
    """Discover/download SRTM tiles and derive a topographic D8 catchment."""
    request_id = get_request_id(request)
    bbox = tuple(payload.analysis_bbox_wgs84)
    outlet = tuple(payload.outlet_wgs84)
    target_crs = payload.target_crs
    if target_crs is None:
        center_lon = (bbox[0] + bbox[2]) / 2.0
        center_lat = (bbox[1] + bbox[3]) / 2.0
        zone = max(1, min(60, int((center_lon + 180.0) // 6.0) + 1))
        target_crs = f"EPSG:{32600 + zone if center_lat >= 0 else 32700 + zone}"
    cache_root = Path(os.getenv("ROOTPULSE_TERRAIN_CACHE_DIR", "/tmp/rootpulse-terrain-cache"))
    request_key = hashlib.sha256(
        json.dumps(
            {
                "bbox": bbox, "outlet": outlet, "target_crs": target_crs,
                "channel_threshold_km2": payload.channel_threshold_km2,
                "max_snap_distance_m": payload.max_snap_distance_m,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    output_dir = cache_root / request_key
    try:
        result = await run_in_threadpool(
            run_srtm_catchment_pipeline,
            analysis_bbox_wgs84=bbox,
            outlet_wgs84=outlet,
            target_crs=target_crs,
            channel_threshold_km2=payload.channel_threshold_km2,
            output_dir=output_dir,
            max_snap_distance_m=payload.max_snap_distance_m,
        )
    except (SrtmHydrologyPipelineError, HydrologyAnalysisError) as exc:
        logger.warning("SRTM catchment analysis unavailable: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "request_id": request_id,
                "error": "srtm_catchment_analysis_unavailable",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "source_id": "nasa_srtm_gl1_v003",
        "data": {
            "download": result["download"],
            "projected_dem": result["projected_dem"],
            "hydrology": result["hydrology"],
            "raster_artifact_names": sorted(result["raster_outputs"].keys()),
        },
        "storage": {
            "configured_cache_directory": bool(os.getenv("ROOTPULSE_TERRAIN_CACHE_DIR")),
            "durability": (
                "DEPLOYMENT_STORAGE_DEPENDENT"
                if os.getenv("ROOTPULSE_TERRAIN_CACHE_DIR")
                else "EPHEMERAL_LOCAL_CACHE"
            ),
        },
        "evidence_class": "REMOTE_SENSING_ESTIMATE",
        "operational_flood_warning_allowed": False,
        "operational_irrigation_recommendation_allowed": False,
    }


@app.post(
    "/v1/hydrology/imerg/basin/aggregate",
    tags=["hydrology"],
    dependencies=[Depends(authenticate)],
)
async def aggregate_imerg_basin_endpoint(
    payload: ImergBasinAggregationRequest,
    request: Request,
):
    """Fetch one IMERG granule and calculate catchment-area mean rainfall."""
    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            fetch_gpm_imerg_basin_half_hourly,
            payload.basin_geometry,
            catchment_id=payload.catchment_id,
            target_start=payload.target_start,
            run_type=payload.run_type,
            max_lag_hours=payload.max_lag_hours,
        )
    except GpmImergBasinAggregationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "request_id": request_id,
                "error": "imerg_basin_aggregation_unavailable",
                "detail": str(exc),
            },
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "raw_precipitation_is_effective_rainfall": False,
        "official_emergency_warning": False,
    }


@app.post(
    "/v1/hydrology/flash-flood/screen",
    tags=["hydrology"],
    dependencies=[Depends(authenticate)],
)
async def screen_flash_flood_endpoint(
    payload: FlashFloodScreenRequest,
    request: Request,
):
    """Screen IMERG half-hourly rainfall against a cited basin-specific rule."""
    request_id = get_request_id(request)
    try:
        result = assess_flash_flood_screen(
            payload.intervals,
            rainfall_source=payload.rainfall_source,
            catchment=payload.catchment,
            trigger_rule=payload.trigger_rule,
        )
    except FlashFloodScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_flash_flood_screen", "detail": str(exc)},
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "official_emergency_warning": False,
    }


@app.post(
    "/v1/agronomy/references/yemen/resolve",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def resolve_yemen_agronomic_reference_endpoint(
    payload: YemenAgronomicReferenceRequest,
    request: Request,
):
    """Resolve only cited Yemen crop references matching exact evidence scope."""
    request_id = get_request_id(request)
    try:
        result = resolve_yemen_crop_references(
            crop_code=payload.crop_code,
            region_code=payload.region_code,
            season_code=payload.season_code,
            cultivar_scope=payload.cultivar_scope,
        )
    except AgronomicReferenceResolutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_agronomic_reference_query", "detail": str(exc)},
        ) from exc
    return {"request_id": request_id, "data": result}


@app.post(
    "/v1/agronomy/crop-health/graphiola/context",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_graphiola_context_endpoint(
    payload: GraphiolaContextRequest,
    request: Request,
):
    """Compare date-palm weather observations with the local Yemen study context."""
    request_id = get_request_id(request)
    try:
        result = assess_date_palm_graphiola_context(
            payload.records,
            region_code=payload.region_code,
            cultivar_name=payload.cultivar_name,
            source=payload.source,
            tree_age_years=payload.tree_age_years,
        )
    except CropHealthScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_graphiola_context", "detail": str(exc)},
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "diagnosis": False,
        "disease_probability": None,
    }


@app.post(
    "/v1/agronomy/crop-health/bactrocera-zonata/surveillance",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_bactrocera_surveillance_endpoint(
    payload: BactroceraSurveillanceRequest,
    request: Request,
):
    request_id = get_request_id(request)
    try:
        result = assess_bactrocera_zonata_surveillance(
            crop_code=payload.crop_code,
            region_code=payload.region_code,
            observed_on=payload.observed_on,
            trap_capture_count=payload.trap_capture_count,
            species_identified=payload.species_identified,
            source_reference=payload.source_reference,
            fruit_ripening_observed=payload.fruit_ripening_observed,
        )
    except CropHealthScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_bactrocera_surveillance", "detail": str(exc)},
        ) from exc
    return {"request_id": request_id, "data": result, "pesticide_recommendation": False}


@app.post(
    "/v1/agronomy/crop-health/coffee-berry-moth/differential",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_coffee_berry_moth_endpoint(
    payload: CoffeeBerryMothDifferentialRequest,
    request: Request,
):
    request_id = get_request_id(request)
    try:
        result = assess_yemen_coffee_berry_moth_differential(
            region_code=payload.region_code,
            local_symptom_label=payload.local_symptom_label,
            verified_cause=payload.verified_cause,
            source_reference=payload.source_reference,
        )
    except CropHealthScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_coffee_differential", "detail": str(exc)},
        ) from exc
    return {"request_id": request_id, "data": result, "pesticide_recommendation": False}


@app.post(
    "/v1/agronomy/crop-health/sorghum/early-pest-surveillance",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_sorghum_pest_endpoint(
    payload: SorghumEarlyPestSurveillanceRequest,
    request: Request,
):
    request_id = get_request_id(request)
    try:
        result = assess_sorghum_early_pest_surveillance(
            region_code=payload.region_code,
            days_after_sowing=payload.days_after_sowing,
            observed_species=payload.observed_species,
            field_observation_reference=payload.field_observation_reference,
        )
    except CropHealthScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_sorghum_surveillance", "detail": str(exc)},
        ) from exc
    return {"request_id": request_id, "data": result, "pesticide_recommendation": False}


@app.post(
    "/v1/agronomy/crop-health/red-palm-weevil/surveillance",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_red_palm_weevil_endpoint(
    payload: RedPalmWeevilSurveillanceRequest,
    request: Request,
):
    """Create a referral screen from verified field/trap observations only."""
    request_id = get_request_id(request)
    try:
        result = assess_red_palm_weevil_surveillance(payload.observations)
    except CropHealthScreeningError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "invalid_pest_surveillance", "detail": str(exc)},
        ) from exc
    return {
        "request_id": request_id,
        "data": result,
        "pesticide_recommendation": False,
    }


@app.post(
    "/v1/agronomy/irrigation-advisory/daily",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def daily_irrigation_advisory(
    payload: DailyIrrigationAdvisoryRequest,
    request: Request,
):
    """Calculate a daily root-zone advisory with strict evidence release gates."""

    request_id = get_request_id(request)
    try:
        result = calculate_daily_irrigation_advisory(payload.model_dump())
        return {
            "request_id": request_id,
            "data": result,
            "scientific_note": (
                "The calculation uses the FAO-56 single-Kc daily approximation. "
                "Operational instructions are returned only when all required "
                "field evidence, freshness, infiltration, salinity and drainage "
                "gates pass. Forecast/reference-only inputs remain blocked."
            ),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_daily_irrigation_advisory",
                "detail": str(exc),
            },
        ) from exc


@app.get(
    "/v1/reference/crops",
    tags=["reference"],
    dependencies=[Depends(authenticate)],
)
async def get_crop_reference_catalog():
    """Return the versioned FAO-56 crop reference catalogue and scenarios."""
    try:
        return list_crop_references()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "crop_reference_catalog_unavailable", "detail": str(exc)},
        ) from exc


class Fao56Et0Request(BaseModel):
    """Measured daily weather inputs for the FAO-56 Penman-Monteith equation."""

    model_config = ConfigDict(extra="forbid")

    tmax_c: float = Field(ge=-40, le=60)
    tmin_c: float = Field(ge=-50, le=55)
    rhmax_percent: float = Field(ge=0, le=100)
    rhmin_percent: float = Field(ge=0, le=100)
    wind_speed_2m_m_s: float = Field(ge=0, le=75)
    solar_radiation_mj_m2_day: float = Field(ge=0, le=45)
    elevation_m: float = Field(ge=-500, le=6000)
    latitude_deg: float = Field(ge=-90, le=90)
    day_of_year: int = Field(ge=1, le=366)
    station_utc_offset_minutes: int = Field(ge=-720, le=840)
    source_id: str = Field(min_length=1, max_length=160)
    observed_at_utc: datetime
    weather_input_quality: str = Field(default="FIELD_MEASURED", max_length=32)
    local_validation_id: str = Field(default="", max_length=160)

    @field_validator(
        "tmax_c", "tmin_c", "rhmax_percent", "rhmin_percent",
        "wind_speed_2m_m_s", "solar_radiation_mj_m2_day",
        "elevation_m", "latitude_deg",
    )
    @classmethod
    def validate_finite_et0_values(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Weather inputs must be finite.")
        return value

    @field_validator("observed_at_utc")
    @classmethod
    def validate_observation_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at_utc must include a timezone.")
        return value

    @field_validator("weather_input_quality")
    @classmethod
    def validate_weather_quality(cls, value: str) -> str:
        if value not in {"FIELD_MEASURED", "ESTIMATED"}:
            raise ValueError("weather_input_quality must be FIELD_MEASURED or ESTIMATED.")
        return value

    @model_validator(mode="after")
    def validate_daily_weather(self):
        if self.tmax_c < self.tmin_c:
            raise ValueError("tmax_c must be greater than or equal to tmin_c.")
        if self.rhmax_percent < self.rhmin_percent:
            raise ValueError("rhmax_percent must be greater than or equal to rhmin_percent.")
        if self.weather_input_quality == "ESTIMATED" and self.local_validation_id:
            raise ValueError("Estimated weather cannot carry a local measured-data validation id.")
        return self


@app.post(
    "/v1/weather/et0/fao56",
    tags=["weather"],
    dependencies=[Depends(authenticate)],
)
async def calculate_reference_et0(payload: Fao56Et0Request, request: Request):
    """Calculate daily ET0 from weather observations using FAO-56 Rev.1 PM."""

    request_id = get_request_id(request)
    now = datetime.now(timezone.utc)
    observed = payload.observed_at_utc.astimezone(timezone.utc)
    station_local_observation = observed + timedelta(minutes=payload.station_utc_offset_minutes)
    if station_local_observation.timetuple().tm_yday != payload.day_of_year:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "day_of_year_does_not_match_station_local_date"},
        )
    age_seconds = (now - observed).total_seconds()
    if age_seconds < -300:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"request_id": request_id, "error": "future_weather_observation"},
        )
    freshness = "FRESH" if age_seconds <= 24 * 3600 else "STALE"

    try:
        result = await run_in_threadpool(
            calculate_fao56_et0_daily,
            tmax_c=payload.tmax_c,
            tmin_c=payload.tmin_c,
            rhmax_percent=payload.rhmax_percent,
            rhmin_percent=payload.rhmin_percent,
            wind_speed_2m_m_s=payload.wind_speed_2m_m_s,
            solar_radiation_mj_m2_day=payload.solar_radiation_mj_m2_day,
            elevation_m=payload.elevation_m,
            latitude_deg=payload.latitude_deg,
            day_of_year=payload.day_of_year,
        )
        if payload.weather_input_quality == "ESTIMATED":
            et0_quality = "ESTIMATED"
        elif payload.local_validation_id:
            et0_quality = "LOCALLY_VALIDATED"
        else:
            et0_quality = "CALCULATED_FROM_MEASURED_WEATHER"

        eligible = (
            et0_quality == "LOCALLY_VALIDATED"
            and freshness == "FRESH"
        )
        return {
            "request_id": request_id,
            "data": result,
            "provenance": {
                "source_id": payload.source_id,
                "observed_at_utc": observed.isoformat(),
                "weather_input_quality": payload.weather_input_quality,
                "local_validation_id": payload.local_validation_id or None,
                "et0_quality": et0_quality,
                "freshness": freshness,
                "eligible_for_advisory_quality_gate": eligible,
            },
            "operational_recommendation_allowed": False,
            "scientific_note": (
                "ET0 is calculated, not directly measured. A local validation "
                "record is required before this ET0 evidence can pass the "
                "irrigation-advisory quality gate. This endpoint alone never "
                "authorizes an irrigation instruction."
            ),
        }
    except Fao56Et0Error as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_fao56_weather_inputs",
                "detail": str(exc),
            },
        ) from exc


@app.get(
    "/v1/reference/soil",
    tags=["reference"],
    dependencies=[Depends(authenticate)],
)
async def get_soil_catalog():
    """Return reference soil classes and field/laboratory evidence requirements."""
    try:
        return get_soil_reference_catalog()
    except ReferenceCatalogueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "soil_reference_catalog_unavailable", "detail": str(exc)},
        ) from exc


@app.get(
    "/v1/reference/irrigation",
    tags=["reference"],
    dependencies=[Depends(authenticate)],
)
async def get_irrigation_catalog():
    """Return reference irrigation methods and historical context."""
    try:
        return get_irrigation_reference_catalog()
    except ReferenceCatalogueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "irrigation_reference_catalog_unavailable", "detail": str(exc)},
        ) from exc



class EvidenceSensitivityRequest(BaseModel):
    """Context-bound evidence fusion and non-operational water-balance sensitivity."""

    model_config = ConfigDict(extra="forbid")

    farm_id: str = Field(min_length=1, max_length=128)
    crop_code: str = Field(min_length=1, max_length=64)
    growth_stage_code: str = Field(min_length=1, max_length=32)
    valid_date: calendar_date
    soil_layer_top_cm: float = Field(ge=0, le=500)
    soil_layer_bottom_cm: float = Field(gt=0, le=500)
    evidence_records: list[dict] = Field(min_length=1, max_length=250)

    @field_validator("soil_layer_top_cm", "soil_layer_bottom_cm")
    @classmethod
    def validate_finite_soil_depth(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Soil layer depths must be finite.")
        return value

    @model_validator(mode="after")
    def validate_soil_layer(self):
        if self.soil_layer_bottom_cm <= self.soil_layer_top_cm:
            raise ValueError("soil_layer_bottom_cm must exceed soil_layer_top_cm.")
        return self


@app.post(
    "/v1/agronomy/evidence/sensitivity",
    tags=["agronomy"],
    dependencies=[Depends(authenticate)],
)
async def assess_evidence_sensitivity(
    payload: EvidenceSensitivityRequest,
    request: Request,
):
    """Fuse context-matched evidence and run bounded sensitivity only.

    This endpoint never emits an irrigation depth, volume, runtime, or
    operational instruction. It is an evidence-assessment integration path,
    not an automatic ingestion service or field-validation attestation.
    """
    request_id = get_request_id(request)
    expected_context = {
        "farm_id": payload.farm_id.strip(),
        "crop_code": payload.crop_code.strip(),
        "growth_stage_code": payload.growth_stage_code.strip(),
        "valid_date": payload.valid_date.isoformat(),
        "soil_layer_top_cm": payload.soil_layer_top_cm,
        "soil_layer_bottom_cm": payload.soil_layer_bottom_cm,
    }
    try:
        fusion = fuse_parameter_ranges(
            payload.evidence_records,
            expected_context=expected_context,
        )
        required_parameters = (
            "et0_mm_day",
            "kc",
            "p_at_et0_5",
            "field_capacity",
            "wilting_point",
            "effective_root_depth_m",
            "effective_soil_depth_m",
            "previous_depletion_mm",
            "effective_rainfall_mm",
            "net_irrigation_applied_mm",
        )
        missing = [
            name for name in required_parameters
            if name not in fusion["parameter_ranges"]
        ]
        if fusion["conflicted_parameters"]:
            return {
                "request_id": request_id,
                "assessment_status": "BLOCKED_BY_CONFLICTED_EVIDENCE",
                "context": expected_context,
                "evidence_fusion": fusion,
                "missing_parameters": missing,
                "sensitivity": None,
                "operational_recommendation_allowed": False,
                "instruction": None,
            }
        if missing:
            return {
                "request_id": request_id,
                "assessment_status": "EVIDENCE_INCOMPLETE",
                "context": expected_context,
                "evidence_fusion": fusion,
                "missing_parameters": missing,
                "sensitivity": None,
                "operational_recommendation_allowed": False,
                "instruction": None,
            }

        sensitivity = await run_in_threadpool(
            analyze_bounded_root_zone_balance,
            fusion["parameter_ranges"],
        )
        return {
            "request_id": request_id,
            "assessment_status": "SENSITIVITY_ASSESSED_NON_OPERATIONAL",
            "context": expected_context,
            "evidence_fusion": fusion,
            "missing_parameters": [],
            "sensitivity": sensitivity,
            "operational_recommendation_allowed": False,
            "instruction": None,
            "scientific_note": (
                "The output is a deterministic low/mid/high sensitivity grid, "
                "not a probability or confidence interval. It does not "
                "authorize irrigation and does not replace local field validation."
            ),
        }
    except (EvidenceFusionError, BoundedWaterBalanceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_evidence_sensitivity_request",
                "detail": str(exc),
            },
        ) from exc



class HistoricalWeatherRequest(BaseModel):
    """Daily ERA5 reanalysis request for a farm coordinate."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    start_date: calendar_date
    end_date: calendar_date

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_historical_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinates must be finite.")
        return value

    @model_validator(mode="after")
    def validate_historical_interval(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be earlier than start_date.")
        if (self.end_date - self.start_date).days + 1 > 366:
            raise ValueError("Historical weather interval must not exceed 366 days.")
        return self


@app.post(
    "/v1/weather/historical",
    tags=["weather"],
    dependencies=[Depends(authenticate)],
)
async def get_historical_weather_endpoint(
    payload: HistoricalWeatherRequest,
    request: Request,
):
    """Return ERA5 reanalysis, retaining model provenance and missing data."""
    request_id = get_request_id(request)
    try:
        result = await run_in_threadpool(
            fetch_historical_weather,
            payload.latitude,
            payload.longitude,
            payload.start_date,
            payload.end_date,
        )
        return {
            "request_id": request_id,
            "data": result,
            "scientific_note": (
                "ERA5 is gridded reanalysis, not a local weather-station "
                "measurement. Raw precipitation is not effective rainfall. "
                "The daily FAO-56 ET0 recalculation is diagnostic only and "
                "does not constitute independent validation or authorize "
                "an operational irrigation recommendation."
            ),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_historical_weather_request",
                "detail": str(exc),
            },
        ) from exc
    except HistoricalWeatherError as exc:
        logger.warning(
            "Historical weather unavailable request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "historical_weather_provider_unavailable",
                "detail": str(exc),
            },
        ) from exc



class WeatherModelComparisonRequest(BaseModel):
    """Compare archived ECMWF IFS forecasts with ERA5-Seamless reanalysis."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    start_date: calendar_date
    end_date: calendar_date

    @field_validator("latitude", "longitude")
    @classmethod
    def validate_finite_comparison_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinates must be finite.")
        return value

    @model_validator(mode="after")
    def validate_comparison_interval(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be earlier than start_date.")
        if self.start_date < calendar_date(2022, 11, 7):
            raise ValueError("ECMWF IFS historical forecast archive starts on 2022-11-07.")
        if (self.end_date - self.start_date).days + 1 > 31:
            raise ValueError("Weather comparison interval must not exceed 31 days.")
        return self


@app.post(
    "/v1/weather/model-comparison",
    tags=["weather"],
    dependencies=[Depends(authenticate)],
)
async def compare_weather_models_endpoint(
    payload: WeatherModelComparisonRequest,
    request: Request,
):
    """Compare ECMWF IFS archived model output against ERA5-Seamless reanalysis.

    The difference metrics are model disagreement, not measured forecast error.
    No bias correction, averaging, or operational irrigation release is applied.
    """
    request_id = get_request_id(request)
    try:
        historical_forecast = await run_in_threadpool(
            fetch_historical_forecast,
            payload.latitude,
            payload.longitude,
            payload.start_date,
            payload.end_date,
        )
        reanalysis = await run_in_threadpool(
            fetch_historical_weather,
            payload.latitude,
            payload.longitude,
            payload.start_date,
            payload.end_date,
        )
        comparison = compare_weather_products(historical_forecast, reanalysis)
        return {
            "request_id": request_id,
            "data": {
                "historical_forecast": historical_forecast,
                "reanalysis": reanalysis,
                "comparison": comparison,
            },
            "scientific_note": (
                "ECMWF IFS historical forecast output and ERA5-Seamless "
                "reanalysis are both model products. Their differences are "
                "not measured forecast error, confidence intervals, or a "
                "validated bias correction."
            ),
            "operational_recommendation_allowed": False,
        }
    except (HistoricalForecastError, HistoricalWeatherError) as exc:
        logger.warning(
            "Weather model comparison provider unavailable request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "weather_model_comparison_provider_unavailable",
                "detail": str(exc),
            },
        ) from exc
    except (ValueError, WeatherComparisonError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "invalid_weather_model_comparison_request",
                "detail": str(exc),
            },
        ) from exc



class Sentinel2TimeSeriesRequest(BaseModel):
    """Build a monthly sequence of screened Sentinel-2 parcel observations."""

    model_config = ConfigDict(extra="forbid")

    intersects: dict
    start_datetime: str = Field(min_length=20, max_length=40)
    end_datetime: str = Field(min_length=20, max_length=40)
    cloud_cover_max: float = Field(default=30, ge=0, le=100)
    minimum_valid_pixels: int = Field(default=25, ge=1, le=100000)
    max_scenes: int = Field(default=12, ge=1, le=24)


@app.post(
    "/v1/earth-observation/sentinel-2/time-series",
    tags=["earth-observation"],
    dependencies=[Depends(authenticate)],
)
async def process_sentinel2_time_series(
    payload: Sentinel2TimeSeriesRequest,
    request: Request,
):
    """Process one best-available scene per calendar month for a farm polygon.

    Each scene is processed independently. No cross-scene averaging, gap
    filling, root-zone moisture inference, or irrigation instruction occurs.
    """
    request_id = get_request_id(request)
    try:
        catalogue = await run_in_threadpool(
            search_copernicus_items_all_pages,
            payload.intersects,
            payload.start_datetime,
            payload.end_datetime,
            "sentinel-2-l2a",
            50,
            payload.cloud_cover_max,
            10,
        )
        candidates = [
            item for item in catalogue["items"]
            if has_required_sentinel2_assets(item)
            and item.get("cloud_cover_percent") is not None
        ]
        monthly = {}
        for item in candidates:
            month = item["acquired_at"][:7]
            current = monthly.get(month)
            if current is None:
                monthly[month] = item
                continue
            current_rank = (
                current["cloud_cover_percent"],
                -len(current["acquired_at"]),
                current["acquired_at"],
            )
            if item["cloud_cover_percent"] < current["cloud_cover_percent"] or (
                item["cloud_cover_percent"] == current["cloud_cover_percent"]
                and item["acquired_at"] > current["acquired_at"]
            ):
                monthly[month] = item

        selected = [monthly[key] for key in sorted(monthly)]
        omitted_month_count = max(0, len(selected) - payload.max_scenes)
        if omitted_month_count:
            selected = selected[-payload.max_scenes:]

        observations = []
        for item in selected:
            try:
                data = await run_in_threadpool(
                    process_sentinel2_item,
                    item,
                    payload.intersects,
                    payload.minimum_valid_pixels,
                )
                observations.append({
                    "item_id": item["item_id"],
                    "acquired_at": item["acquired_at"],
                    "month": item["acquired_at"][:7],
                    "scene_cloud_cover_percent": item["cloud_cover_percent"],
                    "status": data.get("status", "PROCESSED"),
                    "data": data,
                    "error": None,
                })
            except Sentinel2ProcessingError as exc:
                observations.append({
                    "item_id": item["item_id"],
                    "acquired_at": item["acquired_at"],
                    "month": item["acquired_at"][:7],
                    "scene_cloud_cover_percent": item["cloud_cover_percent"],
                    "status": "PROCESSING_FAILED",
                    "data": None,
                    "error": str(exc),
                })

        failed_count = sum(item["status"] == "PROCESSING_FAILED" for item in observations)
        usable_count = sum(
            isinstance(item.get("data"), dict)
            and item["data"].get("status") == "USABLE_SURFACE_INDICATORS"
            for item in observations
        )
        non_usable_count = sum(
            isinstance(item.get("data"), dict)
            and item["data"].get("status") != "USABLE_SURFACE_INDICATORS"
            for item in observations
        )
        if catalogue.get("pagination_truncated") or omitted_month_count or failed_count or non_usable_count:
            overall_status = "PARTIAL_TIME_SERIES"
        elif not observations:
            overall_status = "NO_PROCESSABLE_SCENES"
        elif usable_count == 0:
            overall_status = "NO_USABLE_SURFACE_OBSERVATIONS"
        else:
            overall_status = "MONTHLY_TIME_SERIES_PROCESSED"

        return {
            "request_id": request_id,
            "source_id": "copernicus_sentinel_2_l2a",
            "status": overall_status,
            "catalogue": {
                "returned_items": catalogue["returned_items"],
                "page_count": catalogue.get("page_count", 1),
                "pagination_truncated": catalogue.get("pagination_truncated", False),
                "has_more_results": catalogue.get("has_more_results", False),
            },
            "selection": {
                "policy": "LOWEST_SCENE_CLOUD_COVER_THEN_NEWEST_PER_CALENDAR_MONTH",
                "candidate_scene_count": len(candidates),
                "selected_month_count": len(observations),
                "omitted_month_count_due_to_max_scenes": omitted_month_count,
                "max_scenes": payload.max_scenes,
            },
            "observations": observations,
            "summary": {
                "usable_scene_count": usable_count,
                "failed_scene_count": failed_count,
                "non_usable_scene_count": non_usable_count,
                "missing_months_are_not_interpolated": True,
                "cross_scene_averaging_performed": False,
            },
            "operational_recommendation_allowed": False,
            "root_zone_soil_moisture_estimated": False,
            "instruction": None,
            "scientific_note": (
                "Each monthly observation is an independently processed Sentinel-2 L2A scene. "
                "Scene-level cloud cover is not a parcel cloud mask; per-pixel SCL screening "
                "is applied during processing. NDVI/NDMI are spectral indicators, not "
                "root-zone soil moisture, field measurements, or irrigation instructions. "
                "Missing months remain gaps and are never filled or averaged."
            ),
        }
    except (ValueError, Sentinel2ProcessingError) as exc:
        logger.warning(
            "Sentinel-2 time series rejected request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "request_id": request_id,
                "error": "sentinel_2_time_series_rejected",
                "detail": str(exc),
            },
        ) from exc
    except CopernicusStacError as exc:
        logger.warning(
            "Sentinel-2 time series catalogue failure request_id=%s error=%s",
            request_id,
            str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "request_id": request_id,
                "error": "copernicus_catalogue_unavailable",
                "detail": "Copernicus STAC did not return a valid complete catalogue page.",
            },
        ) from exc


# Independent pilot BFF-compatible aliases. They use the same service
# functions and schemas as the canonical /v1 API; only the authentication
# boundary differs. Keep them out of OpenAPI to avoid duplicate operation IDs.
_PILOT_GATEWAY_ROUTES = (
    ("POST", "/farms", create_farmer_farm),
    ("GET", "/farms", get_farmer_farms),
    ("PATCH", "/farms/{farm_id}", update_farmer_farm),
    ("DELETE", "/farms/{farm_id}", archive_farmer_farm),
    ("POST", "/farms/{farm_id}/plots", create_farmer_plot),
    ("GET", "/farms/{farm_id}/plots", get_farmer_plots),
    ("PATCH", "/farms/{farm_id}/plots/{plot_id}", update_farmer_plot),
    ("DELETE", "/farms/{farm_id}/plots/{plot_id}", archive_farmer_plot),
    ("POST", "/farms/{farm_id}/operations", create_farmer_operation),
    ("GET", "/farms/{farm_id}/operations", get_farmer_operations),
    ("POST", "/farms/{farm_id}/plots/{plot_id}/assessments/evaluate", evaluate_saved_farmer_plot),
    ("POST", "/farms/{farm_id}/plots/{plot_id}/evidence/collect", collect_saved_plot_evidence),
    ("GET", "/farms/{farm_id}/plots/{plot_id}/evidence", get_saved_plot_evidence_history),
    ("GET", "/farms/{farm_id}/plots/{plot_id}/evidence/{snapshot_id}", get_saved_plot_evidence_snapshot),
    ("GET", "/farms/{farm_id}/plots/{plot_id}/intelligence", get_saved_plot_intelligence),
    ("GET", "/farms/{farm_id}/assessments", get_farmer_assessments),
    ("GET", "/data-sources", get_data_source_catalog),
    ("POST", "/plots/validate", validate_plot),
    ("POST", "/agronomy/farm-evidence/collect", collect_farm_evidence_endpoint),
    ("POST", "/agronomy/farm-evidence/evaluate", evaluate_farm_evidence_endpoint),
    ("POST", "/agronomy/irrigation-advisory/daily", daily_irrigation_advisory),
    ("POST", "/earth-observation/search", search_earth_observation),
    ("POST", "/earth-observation/sentinel-2/process", process_sentinel2_scene),
    ("GET", "/earth-observation/wapor/mapsets", list_wapor_mapsets),
    ("POST", "/earth-observation/wapor/summary", summarize_wapor_farm_polygon),
    ("POST", "/agronomy/weather-hazards/assess", assess_weather_hazards_endpoint),
    ("POST", "/hydrology/srtm/catchment/analyze", analyze_srtm_catchment_endpoint),
    ("POST", "/hydrology/imerg/basin/aggregate", aggregate_imerg_basin_endpoint),
    ("POST", "/hydrology/flash-flood/screen", screen_flash_flood_endpoint),
    ("POST", "/agronomy/references/yemen/resolve", resolve_yemen_agronomic_reference_endpoint),
    ("POST", "/agronomy/crop-health/graphiola/context", assess_graphiola_context_endpoint),
    ("POST", "/agronomy/crop-health/bactrocera-zonata/surveillance", assess_bactrocera_surveillance_endpoint),
    ("POST", "/agronomy/crop-health/coffee-berry-moth/differential", assess_coffee_berry_moth_endpoint),
    ("POST", "/agronomy/crop-health/sorghum/early-pest-surveillance", assess_sorghum_pest_endpoint),
    ("POST", "/agronomy/crop-health/red-palm-weevil/surveillance", assess_red_palm_weevil_endpoint),
)

for _method, _suffix, _endpoint in _PILOT_GATEWAY_ROUTES:
    app.add_api_route(
        "/api/rootpulse/v1" + _suffix,
        _endpoint,
        methods=[_method],
        dependencies=[Depends(authenticate)],
        include_in_schema=False,
        name="pilot_gateway_" + _endpoint.__name__,
    )

