"""Owner-scoped PostgreSQL persistence for RootPulse farmer records.

This module deliberately has no in-memory fallback and never runs migrations
at import/startup. Provision the dedicated schema before enabling these routes.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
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


def farmer_database_readiness() -> dict[str, Any]:
    """Check farmer-store connectivity and the required migration without exposing secrets."""
    if not os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip():
        return {
            "ready": False,
            "configured": False,
            "reachable": False,
            "schema_ready": False,
            "status": "NOT_CONFIGURED",
            "migration_version": None,
        }

    required_tables = (
        "rootpulse_schema_migrations",
        "rootpulse_accounts",
        "rootpulse_farms",
        "rootpulse_plots",
        "rootpulse_farm_operations",
        "rootpulse_assessments",
        "rootpulse_evidence_snapshots",
    )
    try:
        with _connect() as connection:
            rows = connection.execute(
                """
                SELECT table_name, to_regclass(table_name) IS NOT NULL AS present
                FROM unnest(%s::text[]) AS required(table_name)
                """,
                (list(required_tables),),
            ).fetchall()
            missing_tables = [
                row["table_name"] for row in rows if not row["present"]
            ]
            if missing_tables:
                return {
                    "ready": False,
                    "configured": True,
                    "reachable": True,
                    "schema_ready": False,
                    "status": "SCHEMA_INCOMPLETE",
                    "migration_version": None,
                }

            migration = connection.execute(
                """
                SELECT version
                FROM rootpulse_schema_migrations
                WHERE version = %s
                """,
                ("2026_12_24_001",),
            ).fetchone()
            if migration is None:
                return {
                    "ready": False,
                    "configured": True,
                    "reachable": True,
                    "schema_ready": False,
                    "status": "MIGRATION_MISSING",
                    "migration_version": None,
                }
        return {
            "ready": True,
            "configured": True,
            "reachable": True,
            "schema_ready": True,
            "status": "READY",
            "migration_version": "2026_12_24_001",
        }
    except Exception as exc:
        # Only the exception class is returned; never expose a DSN or driver message.
        return {
            "ready": False,
            "configured": True,
            "reachable": False,
            "schema_ready": False,
            "status": "UNAVAILABLE",
            "error_type": type(exc).__name__,
            "migration_version": None,
        }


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
            active_farm = conn.execute(
                """SELECT farm_id FROM rootpulse_farms
                   WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL""",
                (farm_id, owner_subject),
            ).fetchone()
            if active_farm is None:
                raise FarmRecordNotFound("Farm was not found.")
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


def get_farm(owner_subject: str, farm_id: UUID) -> dict[str, Any]:
    try:
        with _connect() as conn:
            row = conn.execute(
                """SELECT farm_id, owner_subject, name, latitude, longitude, timezone
                   FROM rootpulse_farms
                   WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL""",
                (farm_id, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Farm was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read farm record.") from exc


def get_plot(owner_subject: str, farm_id: UUID, plot_id: UUID) -> dict[str, Any]:
    try:
        with _connect() as conn:
            row = conn.execute(
                """SELECT plot_id, farm_id, owner_subject, name, geometry_geojson,
                          crop_code, planting_date, area_m2
                   FROM rootpulse_plots
                   WHERE plot_id = %s AND farm_id = %s
                     AND owner_subject = %s AND archived_at IS NULL
                     AND EXISTS (
                       SELECT 1 FROM rootpulse_farms f
                       WHERE f.farm_id = rootpulse_plots.farm_id
                         AND f.owner_subject = %s AND f.archived_at IS NULL
                     )""",
                (plot_id, farm_id, owner_subject, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Plot was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read plot record.") from exc


def create_operation(owner_subject: str, farm_id: UUID, *, plot_id: UUID | None,
                     operation_type: str, occurred_at: Any,
                     payload: dict[str, Any],
                     client_operation_id: UUID | None = None) -> dict[str, Any]:
    try:
        encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Operation payload must contain finite JSON values.") from exc
    if len(encoded.encode("utf-8")) > 65536:
        raise ValueError("Operation payload exceeds the 64 KB limit.")
    operation_id = client_operation_id or uuid4()
    try:
        with _connect() as conn:
            active_farm = conn.execute(
                """SELECT farm_id FROM rootpulse_farms
                   WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL""",
                (farm_id, owner_subject),
            ).fetchone()
            if active_farm is None:
                raise FarmRecordNotFound("Farm was not found.")
            if plot_id is not None:
                active_plot = conn.execute(
                    """SELECT plot_id FROM rootpulse_plots
                       WHERE plot_id = %s AND farm_id = %s
                         AND owner_subject = %s AND archived_at IS NULL""",
                    (plot_id, farm_id, owner_subject),
                ).fetchone()
                if active_plot is None:
                    raise FarmRecordNotFound("Plot was not found.")
            row = conn.execute(
                """INSERT INTO rootpulse_farm_operations
                     (operation_id, farm_id, plot_id, owner_subject,
                      operation_type, occurred_at, payload)
                   VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                   ON CONFLICT (operation_id) DO NOTHING
                   RETURNING operation_id, farm_id, plot_id, owner_subject,
                             operation_type, occurred_at, payload, created_at""",
                (operation_id, farm_id, plot_id, owner_subject, operation_type,
                 occurred_at, psycopg.types.json.Jsonb(payload)),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    """SELECT operation_id, farm_id, plot_id, owner_subject,
                              operation_type, occurred_at, payload, created_at
                       FROM rootpulse_farm_operations WHERE operation_id = %s""",
                    (operation_id,),
                ).fetchone()
                if row is None or row["owner_subject"] != owner_subject \
                        or row["farm_id"] != farm_id or row["plot_id"] != plot_id \
                        or row["operation_type"] != operation_type \
                        or row["occurred_at"] != occurred_at or row["payload"] != payload:
                    raise FarmRecordConflict(
                        "Client operation ID already belongs to a different operation."
                    )
        if row is None:
            raise FarmStoreUnavailable("Operation insert returned no record.")
        return {key: value for key, value in row.items() if key != "owner_subject"}
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound,
            FarmRecordConflict, ValueError):
        raise
    except psycopg.IntegrityError as exc:
        raise FarmRecordNotFound("Farm or plot was not found or is not owned by this user.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not persist field operation.") from exc


def list_operations(owner_subject: str, farm_id: UUID) -> list[dict[str, Any]]:
    try:
        with _connect() as conn:
            farm = conn.execute(
                "SELECT farm_id FROM rootpulse_farms WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL",
                (farm_id, owner_subject),
            ).fetchone()
            if farm is None:
                raise FarmRecordNotFound("Farm was not found.")
            rows = conn.execute(
                """SELECT operation_id, farm_id, plot_id, operation_type,
                          occurred_at, payload, created_at
                   FROM rootpulse_farm_operations
                   WHERE farm_id = %s AND owner_subject = %s
                   ORDER BY occurred_at DESC, operation_id""",
                (farm_id, owner_subject),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row.get("payload") or {})
            item.update({
                "operation_id": str(row["operation_id"]),
                "farm_id": str(row["farm_id"]),
                "plot_id": str(row["plot_id"]) if row["plot_id"] else None,
                "type": row["operation_type"],
                "occurred_at": row["occurred_at"].isoformat(),
                "created_at": row["created_at"].isoformat(),
            })
            result.append(item)
        return result
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read field operations.") from exc


def create_assessment(owner_subject: str, farm_id: UUID, plot_id: UUID, *,
                      assessment_date: Any, status: str, request_id: str | None,
                      result: dict[str, Any], provenance: dict[str, Any]) -> dict[str, Any]:
    for label, value in (("result", result), ("provenance", provenance)):
        if not isinstance(value, dict):
            raise ValueError(f"Assessment {label} must be an object.")
        try:
            encoded = json.dumps(value, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Assessment {label} must contain finite JSON values.") from exc
        if len(encoded.encode("utf-8")) > 5_000_000:
            raise ValueError(f"Assessment {label} exceeds the 5 MB limit.")
    if status not in {"COMPLETE", "PARTIAL", "FAILED", "PENDING"}:
        raise ValueError("Assessment status is invalid.")
    try:
        with _connect() as conn:
            active_plot = conn.execute(
                """SELECT p.plot_id FROM rootpulse_plots p
                   JOIN rootpulse_farms f ON f.farm_id = p.farm_id
                   WHERE p.plot_id = %s AND p.farm_id = %s
                     AND p.owner_subject = %s AND p.archived_at IS NULL
                     AND f.archived_at IS NULL""",
                (plot_id, farm_id, owner_subject),
            ).fetchone()
            if active_plot is None:
                raise FarmRecordNotFound("Farm or plot was not found.")
            row = conn.execute(
                """INSERT INTO rootpulse_assessments
                     (assessment_id, farm_id, plot_id, owner_subject, assessment_date,
                      status, request_id, result, provenance)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                   RETURNING assessment_id, farm_id, plot_id, assessment_date,
                             status, request_id, result, provenance, created_at""",
                (uuid4(), farm_id, plot_id, owner_subject, assessment_date, status,
                 request_id, psycopg.types.json.Jsonb(result),
                 psycopg.types.json.Jsonb(provenance)),
            ).fetchone()
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except psycopg.IntegrityError as exc:
        raise FarmRecordNotFound("Farm or plot was not found or is not owned by this user.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not persist assessment.") from exc


def list_assessments(
    owner_subject: str,
    farm_id: UUID,
    plot_id: UUID | None = None,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50
    ):
        raise ValueError("Assessment history limit must be from 1 to 50.")
    try:
        with _connect() as conn:
            farm = conn.execute(
                "SELECT farm_id FROM rootpulse_farms WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL",
                (farm_id, owner_subject),
            ).fetchone()
            if farm is None:
                raise FarmRecordNotFound("Farm was not found.")
            if plot_id is not None:
                plot = conn.execute(
                    """SELECT plot_id FROM rootpulse_plots
                       WHERE plot_id = %s AND farm_id = %s
                         AND owner_subject = %s AND archived_at IS NULL""",
                    (plot_id, farm_id, owner_subject),
                ).fetchone()
                if plot is None:
                    raise FarmRecordNotFound("Plot was not found.")
            if plot_id is None:
                query = (
                    """SELECT assessment_id, farm_id, plot_id, assessment_date,
                              status, request_id, result, provenance, created_at
                       FROM rootpulse_assessments
                       WHERE farm_id = %s AND owner_subject = %s
                       ORDER BY assessment_date DESC, created_at DESC"""
                )
                params: tuple[Any, ...] = (farm_id, owner_subject)
            else:
                query = (
                    """SELECT assessment_id, farm_id, plot_id, assessment_date,
                              status, request_id, result, provenance, created_at
                       FROM rootpulse_assessments
                       WHERE farm_id = %s AND owner_subject = %s AND plot_id = %s
                       ORDER BY assessment_date DESC, created_at DESC"""
                )
                params = (farm_id, owner_subject, plot_id)
            if limit is not None:
                query += " LIMIT %s"
                params += (limit,)
            return conn.execute(query, params).fetchall()
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read assessment history.") from exc


def update_farm(owner_subject: str, farm_id: UUID, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"name", "latitude", "longitude", "timezone"}
    if not updates or not set(updates).issubset(allowed):
        raise ValueError("Farm update fields are empty or unsupported.")
    if "name" in updates and (not isinstance(updates["name"], str) or not updates["name"].strip()):
        raise ValueError("Farm name must not be blank.")
    if ("latitude" in updates) != ("longitude" in updates):
        raise ValueError("latitude and longitude must be updated together.")
    if "latitude" in updates:
        lat, lon = updates["latitude"], updates["longitude"]
        if (lat is None) != (lon is None):
            raise ValueError("latitude and longitude must both be set or both be cleared.")
        if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Farm coordinates are outside WGS84 bounds.")
    assignments = [f"{column} = %s" for column in updates]
    values = [updates[column] for column in updates]
    assignments.append("updated_at = NOW()")
    try:
        with _connect() as conn:
            row = conn.execute(
                f"""UPDATE rootpulse_farms SET {", ".join(assignments)}
                    WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL
                    RETURNING farm_id, client_farm_id, name, latitude, longitude, timezone,
                              created_at, updated_at""",
                (*values, farm_id, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Farm was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not update farm record.") from exc


def archive_farm(owner_subject: str, farm_id: UUID) -> None:
    try:
        with _connect() as conn:
            row = conn.execute(
                """UPDATE rootpulse_farms SET archived_at = NOW(), updated_at = NOW()
                   WHERE farm_id = %s AND owner_subject = %s AND archived_at IS NULL
                   RETURNING farm_id""",
                (farm_id, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Farm was not found.")
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not archive farm record.") from exc


def update_plot(owner_subject: str, farm_id: UUID, plot_id: UUID,
                updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"name", "geometry_geojson", "crop_code", "planting_date", "area_m2"}
    if not updates or not set(updates).issubset(allowed):
        raise ValueError("Plot update fields are empty or unsupported.")
    if "name" in updates and (not isinstance(updates["name"], str) or not updates["name"].strip()):
        raise ValueError("Plot name must not be blank.")
    if "geometry_geojson" in updates:
        validate_plot_geojson(updates["geometry_geojson"])
    if "area_m2" in updates and updates["area_m2"] is not None:
        area = updates["area_m2"]
        if isinstance(area, bool) or not isinstance(area, (int, float)) or not 0 < area < float("inf"):
            raise ValueError("Plot area must be a finite positive number.")
    assignments = [
        f"{column} = %s::jsonb" if column == "geometry_geojson"
        else f"{column} = %s"
        for column in updates
    ]
    values = [
        psycopg.types.json.Jsonb(updates[column]) if column == "geometry_geojson"
        else updates[column]
        for column in updates
    ]
    assignments.append("updated_at = NOW()")
    try:
        with _connect() as conn:
            row = conn.execute(
                f"""UPDATE rootpulse_plots SET {", ".join(assignments)}
                    WHERE plot_id = %s AND farm_id = %s AND owner_subject = %s
                      AND archived_at IS NULL
                      AND EXISTS (
                        SELECT 1 FROM rootpulse_farms f
                        WHERE f.farm_id = rootpulse_plots.farm_id
                          AND f.owner_subject = %s AND f.archived_at IS NULL
                      )
                    RETURNING plot_id, farm_id, client_plot_id, name, geometry_geojson,
                              crop_code, planting_date, area_m2, created_at, updated_at""",
                (*values, plot_id, farm_id, owner_subject, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Plot was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not update plot record.") from exc


def archive_plot(owner_subject: str, farm_id: UUID, plot_id: UUID) -> None:
    try:
        with _connect() as conn:
            row = conn.execute(
                """UPDATE rootpulse_plots SET archived_at = NOW(), updated_at = NOW()
                   WHERE plot_id = %s AND farm_id = %s AND owner_subject = %s
                     AND archived_at IS NULL
                     AND EXISTS (
                       SELECT 1 FROM rootpulse_farms f
                       WHERE f.farm_id = rootpulse_plots.farm_id
                         AND f.owner_subject = %s AND f.archived_at IS NULL
                     )
                   RETURNING plot_id""",
                (plot_id, farm_id, owner_subject, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Plot was not found.")
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not archive plot record.") from exc


def start_evidence_snapshot(
    owner_subject: str,
    farm_id: UUID,
    plot_id: UUID,
    *,
    assessment_date: Any,
    trigger_type: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create an owner-scoped evidence collection attempt without requiring crop_code."""
    if trigger_type not in {"ON_DEMAND", "SCHEDULED"}:
        raise ValueError("Evidence snapshot trigger type is invalid.")
    if request_id is not None and (
        not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128
    ):
        raise ValueError("Evidence snapshot request ID is invalid.")
    snapshot_id = uuid4()
    try:
        with _connect() as conn:
            row = conn.execute(
                """INSERT INTO rootpulse_evidence_snapshots
                     (snapshot_id, farm_id, plot_id, owner_subject, assessment_date,
                      trigger_type, status, request_id)
                   VALUES (%s, %s, %s, %s, %s, %s, 'RUNNING', %s)
                   RETURNING snapshot_id, farm_id, plot_id, assessment_date,
                             trigger_type, status, request_id, started_at""",
                (snapshot_id, farm_id, plot_id, owner_subject, assessment_date,
                 trigger_type, request_id),
            ).fetchone()
        if row is None:
            raise FarmStoreUnavailable("Evidence snapshot insert returned no record.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordConflict):
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise FarmRecordConflict(
            "An evidence collection is already running for this plot."
        ) from exc
    except psycopg.errors.ForeignKeyViolation as exc:
        raise FarmRecordNotFound("Farm or plot was not found or is not owned by this user.") from exc
    except psycopg.IntegrityError as exc:
        raise FarmStoreUnavailable("Could not start evidence collection safely.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not start evidence collection.") from exc


def complete_evidence_snapshot(
    owner_subject: str,
    snapshot_id: UUID,
    *,
    status: str,
    result: dict[str, Any],
    source_statuses: dict[str, Any],
    error_code: str | None = None,
) -> dict[str, Any]:
    """Finalize a collection attempt and persist raw evidence plus per-source states."""
    if status not in {"COMPLETE", "PARTIAL", "FAILED", "SKIPPED"}:
        raise ValueError("Evidence snapshot status is invalid.")
    if not isinstance(result, dict) or not isinstance(source_statuses, dict):
        raise ValueError("Evidence snapshot result and source statuses must be objects.")
    for label, value, maximum in (
        ("result", result, 5_000_000),
        ("source statuses", source_statuses, 200_000),
    ):
        try:
            encoded = json.dumps(value, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Evidence snapshot {label} must contain finite JSON values.") from exc
        if len(encoded.encode("utf-8")) > maximum:
            raise ValueError(f"Evidence snapshot {label} exceeds the storage limit.")
    if error_code is not None and (
        not isinstance(error_code, str)
        or not 1 <= len(error_code) <= 80
        or any(not (character.isupper() or character.isdigit() or character == "_")
               for character in error_code)
    ):
        raise ValueError("Evidence snapshot error code is invalid.")
    try:
        with _connect() as conn:
            row = conn.execute(
                """UPDATE rootpulse_evidence_snapshots
                   SET status = %s,
                       result = %s::jsonb,
                       source_statuses = %s::jsonb,
                       error_code = %s,
                       completed_at = NOW()
                   WHERE snapshot_id = %s
                     AND owner_subject = %s
                     AND status = 'RUNNING'
                   RETURNING snapshot_id, farm_id, plot_id, assessment_date,
                             trigger_type, status, source_statuses,
                             error_code, started_at, completed_at""",
                (status, psycopg.types.json.Jsonb(result),
                 psycopg.types.json.Jsonb(source_statuses), error_code,
                 snapshot_id, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Running evidence snapshot was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not finalize evidence collection.") from exc


def count_due_evidence_refresh_targets(*, min_interval_hours: int = 24) -> int:
    """Count due active plots without claiming rows, creating snapshots, or changing state."""
    if (isinstance(min_interval_hours, bool)
            or not isinstance(min_interval_hours, int)
            or not 1 <= min_interval_hours <= 168):
        raise ValueError("Evidence refresh interval must be from 1 to 168 hours.")
    try:
        with _connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS eligible_due_count
                   FROM rootpulse_plots p
                   JOIN rootpulse_farms f
                     ON f.farm_id = p.farm_id
                    AND f.owner_subject = p.owner_subject
                   WHERE p.archived_at IS NULL
                     AND f.archived_at IS NULL
                     AND f.latitude IS NOT NULL
                     AND f.longitude IS NOT NULL
                     AND NOT EXISTS (
                         SELECT 1
                         FROM rootpulse_evidence_snapshots running
                         WHERE running.plot_id = p.plot_id
                           AND running.status = 'RUNNING'
                     )
                     AND NOT EXISTS (
                         SELECT 1
                         FROM rootpulse_evidence_snapshots recent
                         WHERE recent.plot_id = p.plot_id
                           AND recent.started_at > NOW() - make_interval(hours => %s)
                     )""",
                (min_interval_hours,),
            ).fetchone()
        return int(row["eligible_due_count"])
    except (FarmStoreNotConfigured, FarmStoreUnavailable, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not count due evidence refresh targets.") from exc


def claim_due_evidence_refresh_targets(
    *, limit: int = 5, min_interval_hours: int = 24,
) -> list[dict[str, Any]]:
    """Atomically claim due active plots for scheduled, crop-independent evidence collection."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ValueError("Evidence refresh limit must be from 1 to 10.")
    if (isinstance(min_interval_hours, bool)
            or not isinstance(min_interval_hours, int)
            or not 1 <= min_interval_hours <= 168):
        raise ValueError("Evidence refresh interval must be from 1 to 168 hours.")
    try:
        with _connect() as conn:
            # Release abandoned claims after two hours. A live collection should not
            # occupy a plot forever if a worker is terminated unexpectedly.
            conn.execute(
                """UPDATE rootpulse_evidence_snapshots
                   SET status = 'FAILED',
                       error_code = 'STALE_RUN_ABANDONED',
                       completed_at = NOW()
                   WHERE status = 'RUNNING'
                     AND started_at < NOW() - INTERVAL '2 hours'"""
            )
            rows = conn.execute(
                """SELECT p.plot_id, p.farm_id, p.owner_subject, p.geometry_geojson,
                          p.crop_code, p.planting_date,
                          f.latitude, f.longitude, f.timezone
                   FROM rootpulse_plots p
                   JOIN rootpulse_farms f
                     ON f.farm_id = p.farm_id
                    AND f.owner_subject = p.owner_subject
                   WHERE p.archived_at IS NULL
                     AND f.archived_at IS NULL
                     AND f.latitude IS NOT NULL
                     AND f.longitude IS NOT NULL
                     AND NOT EXISTS (
                         SELECT 1
                         FROM rootpulse_evidence_snapshots running
                         WHERE running.plot_id = p.plot_id
                           AND running.status = 'RUNNING'
                     )
                     AND NOT EXISTS (
                         SELECT 1
                         FROM rootpulse_evidence_snapshots recent
                         WHERE recent.plot_id = p.plot_id
                           AND recent.started_at > NOW() - make_interval(hours => %s)
                     )
                   ORDER BY (
                       SELECT MAX(previous.started_at)
                       FROM rootpulse_evidence_snapshots previous
                       WHERE previous.plot_id = p.plot_id
                   ) ASC NULLS FIRST,
                   p.updated_at ASC,
                   p.plot_id
                   LIMIT %s
                   FOR UPDATE OF p SKIP LOCKED""",
                (min_interval_hours, limit),
            ).fetchall()
            claimed = []
            for row in rows:
                snapshot_id = uuid4()
                timezone_name = row.get("timezone") or "UTC"
                try:
                    local_zone = ZoneInfo(timezone_name)
                except (ZoneInfoNotFoundError, ValueError):
                    local_zone = timezone.utc
                assessment_date = datetime.now(local_zone).date()
                conn.execute(
                    """INSERT INTO rootpulse_evidence_snapshots
                         (snapshot_id, farm_id, plot_id, owner_subject,
                          assessment_date, trigger_type, status)
                       VALUES (%s, %s, %s, %s, %s, 'SCHEDULED', 'RUNNING')""",
                    (snapshot_id, row["farm_id"], row["plot_id"], 
                     row["owner_subject"], assessment_date),
                )
                target = dict(row)
                target["assessment_date"] = assessment_date
                target["snapshot_id"] = snapshot_id
                claimed.append(target)
        return claimed
    except (FarmStoreNotConfigured, FarmStoreUnavailable, ValueError):
        raise
    except psycopg.IntegrityError as exc:
        raise FarmStoreUnavailable("Could not claim evidence refresh targets safely.") from exc
    except Exception as exc:
        raise FarmStoreUnavailable("Could not claim evidence refresh targets.") from exc



def get_evidence_snapshot(
    owner_subject: str,
    farm_id: UUID,
    plot_id: UUID,
    snapshot_id: UUID,
) -> dict[str, Any]:
    """Return one complete evidence snapshot only to its authenticated farm owner."""
    try:
        with _connect() as conn:
            row = conn.execute(
                """SELECT snapshot_id, farm_id, plot_id, assessment_date,
                          trigger_type, status, request_id, result,
                          source_statuses, error_code, started_at, completed_at
                   FROM rootpulse_evidence_snapshots
                   WHERE snapshot_id = %s
                     AND farm_id = %s
                     AND plot_id = %s
                     AND owner_subject = %s
                     AND EXISTS (
                         SELECT 1
                         FROM rootpulse_farms f
                         JOIN rootpulse_plots p ON p.farm_id = f.farm_id
                         WHERE f.farm_id = rootpulse_evidence_snapshots.farm_id
                           AND p.plot_id = rootpulse_evidence_snapshots.plot_id
                           AND f.owner_subject = %s
                           AND p.owner_subject = %s
                           AND f.archived_at IS NULL
                           AND p.archived_at IS NULL
                     )""",
                (snapshot_id, farm_id, plot_id, owner_subject,
                 owner_subject, owner_subject),
            ).fetchone()
        if row is None:
            raise FarmRecordNotFound("Evidence snapshot was not found.")
        return row
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read evidence snapshot.") from exc

def list_evidence_snapshots(
    owner_subject: str,
    farm_id: UUID,
    plot_id: UUID,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return bounded evidence history only for the authenticated farm owner."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("Evidence history limit must be from 1 to 50.")
    try:
        with _connect() as conn:
            plot = conn.execute(
                """SELECT p.plot_id
                   FROM rootpulse_plots p
                   JOIN rootpulse_farms f ON f.farm_id = p.farm_id
                   WHERE p.plot_id = %s AND p.farm_id = %s
                     AND p.owner_subject = %s AND f.owner_subject = %s
                     AND p.archived_at IS NULL AND f.archived_at IS NULL""",
                (plot_id, farm_id, owner_subject, owner_subject),
            ).fetchone()
            if plot is None:
                raise FarmRecordNotFound("Farm or plot was not found.")
            return conn.execute(
                """SELECT snapshot_id, farm_id, plot_id, assessment_date,
                          trigger_type, status, request_id, result,
                          source_statuses, error_code, started_at, completed_at
                   FROM rootpulse_evidence_snapshots
                   WHERE farm_id = %s AND plot_id = %s AND owner_subject = %s
                   ORDER BY started_at DESC, snapshot_id DESC
                   LIMIT %s""",
                (farm_id, plot_id, owner_subject, limit),
            ).fetchall()
    except (FarmStoreNotConfigured, FarmStoreUnavailable, FarmRecordNotFound, ValueError):
        raise
    except Exception as exc:
        raise FarmStoreUnavailable("Could not read evidence history.") from exc
