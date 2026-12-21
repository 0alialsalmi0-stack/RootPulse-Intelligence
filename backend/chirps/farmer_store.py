"""Owner-scoped PostgreSQL persistence for RootPulse farmer records.

This module deliberately has no in-memory fallback and never runs migrations
at import/startup. Provision the dedicated schema before enabling these routes.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from shapely.geometry import shape
from shapely.validation import explain_validity


class FarmStoreNotConfigured(RuntimeError):
    pass


class FarmStoreUnavailable(RuntimeError):
    pass


class FarmRecordNotFound(LookupError):
    pass


class FarmRecordConflict(ValueError):
    pass


def _database_url() -> str:
    value = os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    if not value:
        raise FarmStoreNotConfigured("Persistent farm database is not configured.")
    return value


def _connect():
    try:
        return psycopg.connect(_database_url(), connect_timeout=5, row_factory=dict_row)
    except FarmStoreNotConfigured:
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Persistent farm database is unavailable.") from exc


def validate_plot_geojson(geometry: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Plot geometry must be a GeoJSON Polygon or MultiPolygon.")
    try:
        encoded = json.dumps(geometry, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Plot geometry must contain finite JSON values only.") from exc
    if len(encoded.encode("utf-8")) > 1_000_000:
        raise ValueError("Plot geometry exceeds the 1 MB request limit.")
    try:
        geom = shape(geometry)
    except Exception as exc:
        raise ValueError("Plot geometry is not valid GeoJSON.") from exc
    if geom.is_empty or not geom.is_valid:
        raise ValueError(f"Plot geometry is invalid: {explain_validity(geom)}")
    if geom.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Plot geometry must resolve to Polygon or MultiPolygon.")
    west, south, east, north = geom.bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Plot geometry coordinates must be within WGS84 longitude/latitude bounds.")
    return geometry


def list_farms(owner_subject: str) -> list[dict[str, Any]]:
    try:
        with _connect() as conn:
            return conn.execute(
                """SELECT farm_id, client_farm_id, name, latitude, longitude, timezone,
                          created_at, updated_at
                   FROM rootpulse_farms
                   WHERE owner_subject = %s AND archived_at IS NULL
                   ORDER BY updated_at DESC, farm_id""",
                (owner_subject,),
            ).fetchall()
    except (FarmStoreNotConfigured, FarmStoreUnavailable):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read farmer records.") from exc


def create_farm(owner_subject: str, *, name: str, latitude: float | None,
                longitude: float | None, timezone: str | None,
                client_farm_id: str | None) -> dict[str, Any]:
    farm_id = uuid4()
    try:
        with _connect() as conn:
            row = conn.execute(
                """INSERT INTO rootpulse_accounts(subject) VALUES (%s)
                   ON CONFLICT (subject) DO UPDATE SET updated_at = NOW()
                   RETURNING subject""",
                (owner_subject,),
            ).fetchone()
            row = conn.execute(
                """INSERT INTO rootpulse_farms
                     (farm_id, owner_subject, client_farm_id, name, latitude, longitude, timezone)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (owner_subject, client_farm_id)
                     DO UPDATE SET name = EXCLUDED.name,
                                   latitude = EXCLUDED.latitude,
                                   longitude = EXCLUDED.longitude,
                                   timezone = EXCLUDED.timezone,
                                   updated_at = NOW(),
                                   archived_at = NULL
                   RETURNING farm_id, client_farm_id, name, latitude, longitude, timezone,
                             created_at, updated_at""",
                (farm_id, owner_subject, client_farm_id, name, latitude, longitude, timezone),
            ).fetchone()
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable):
        raise
    except psycopg.IntegrityError as exc:
        raise FarmRecordConflict("Farm record conflicts with an existing record.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not persist farm record.") from exc


def list_plots(owner_subject: str, farm_id: UUID) -> list[dict[str, Any]]:
    try:
        with _connect() as conn:
            farm = conn.execute(
                "SELECT farm_id FROM rootpulse_farms WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL",
                (farm_id, owner_subject),
            ).fetchone()
            if farm is None:
                raise FarmRecordNotFound("Farm was not found.")
            return conn.execute(
                """SELECT plot_id, farm_id, client_plot_id, name, geometry_geojson,
                          crop_code, planting_date, area_m2, created_at, updated_at
                   FROM rootpulse_plots
                   WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL
                   ORDER BY updated_at DESC, plot_id""",
                (farm_id, owner_subject),
            ).fetchall()
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read plot records.") from exc


def create_plot(owner_subject: str, farm_id: UUID, *, name: str,
                geometry_geojson: dict[str, Any], crop_code: str | None,
                planting_date: Any, area_m2: float | None,
                client_plot_id: str | None) -> dict[str, Any]:
    validate_plot_geojson(geometry_geojson)
    plot_id = uuid4()
    try:
        with _connect() as conn:
            row = conn.execute(
                """INSERT INTO rootpulse_plots
                     (plot_id, farm_id, owner_subject, client_plot_id, name,
                      geometry_geojson, crop_code, planting_date, area_m2)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                   ON CONFLICT (farm_id, client_plot_id)
                     DO UPDATE SET name = EXCLUDED.name,
                                   geometry_geojson = EXCLUDED.geometry_geojson,
                                   crop_code = EXCLUDED.crop_code,
                                   planting_date = EXCLUDED.planting_date,
                                   area_m2 = EXCLUDED.area_m2,
                                   updated_at = NOW(),
                                   archived_at = NULL
                   RETURNING plot_id, farm_id, client_plot_id, name, geometry_geojson,
                             crop_code, planting_date, area_m2, created_at, updated_at""",
                (plot_id, farm_id, owner_subject, client_plot_id, name,
                 psycopg.types.json.Jsonb(geometry_geojson), crop_code, planting_date, area_m2),
            ).fetchone()
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except psycopg.IntegrityError as exc:
        raise FarmRecordNotFound("Farm was not found or plot conflicts with an existing record.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not persist plot record.") from exc
