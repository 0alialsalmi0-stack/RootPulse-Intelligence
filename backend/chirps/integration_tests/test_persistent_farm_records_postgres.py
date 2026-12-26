"""Real PostgreSQL acceptance tests for the persistent farmer-data migration.

The test creates an isolated schema in a disposable CI database. It never
reuses or truncates the provider-cache tables.
"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest


@pytest.fixture
def isolated_database():
    database_url = os.getenv("ROOTPULSE_TEST_POSTGRES_URL", "").strip()
    if not database_url:
        pytest.skip("ROOTPULSE_TEST_POSTGRES_URL is not configured.")

    schema = "rp_farm_test_" + uuid4().hex
    migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    migration_paths = [
        migration_dir / "2026_12_21_001_persistent_farm_records.sql",
        migration_dir / "2026_12_24_001_evidence_snapshots.sql",
    ]
    migration_sql = [path.read_text(encoding="utf-8") for path in migration_paths]

    with psycopg.connect(database_url, autocommit=True, connect_timeout=5) as connection:
        connection.execute(f'CREATE SCHEMA "{schema}"')
        connection.execute(f'SET search_path TO "{schema}"')
        try:
            yield connection, migration_sql
        finally:
            connection.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def _apply(connection, migration_sql: list[str]) -> None:
    for migration in migration_sql:
        connection.execute(migration)


def test_migration_is_repeatable_and_creates_expected_objects(isolated_database):
    connection, migration_sql = isolated_database

    _apply(connection, migration_sql)
    _apply(connection, migration_sql)

    expected_tables = {
        "rootpulse_schema_migrations",
        "rootpulse_accounts",
        "rootpulse_farms",
        "rootpulse_plots",
        "rootpulse_farm_operations",
        "rootpulse_assessments",
        "rootpulse_evidence_snapshots",
    }
    rows = connection.execute(
        """
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'
        """
    ).fetchall()
    assert expected_tables.issubset({row[0] for row in rows})

    ledger = set(connection.execute(
        "SELECT version, count(*) FROM rootpulse_schema_migrations GROUP BY version"
    ).fetchall())
    assert ledger == {("2026_12_21_001", 1), ("2026_12_24_001", 1)}

    indexes = {
        row[0] for row in connection.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
        ).fetchall()
    }
    assert "rootpulse_farms_owner_updated_idx" in indexes
    assert "rootpulse_plots_farm_updated_idx" in indexes
    assert "rootpulse_assessments_farm_date_idx" in indexes
    assert "rootpulse_evidence_snapshots_plot_history_idx" in indexes
    assert "rootpulse_evidence_snapshots_one_running_per_plot_idx" in indexes


def test_owner_scoped_relations_reject_cross_owner_references(isolated_database):
    connection, migration_sql = isolated_database
    _apply(connection, migration_sql)

    farm_a, farm_b, plot_a = uuid4(), uuid4(), uuid4()
    connection.execute(
        "INSERT INTO rootpulse_accounts(subject) VALUES (%s), (%s)",
        ("owner-a", "owner-b"),
    )
    connection.execute(
        """
        INSERT INTO rootpulse_farms(farm_id, owner_subject, name)
        VALUES (%s, 'owner-a', 'Farm A'), (%s, 'owner-b', 'Farm B')
        """,
        (farm_a, farm_b),
    )
    connection.execute(
        """
        INSERT INTO rootpulse_plots(plot_id, farm_id, owner_subject, name, geometry_geojson)
        VALUES (%s, %s, 'owner-a', 'Plot A', '{"type":"Polygon"}'::jsonb)
        """,
        (plot_a, farm_a),
    )

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO rootpulse_plots(plot_id, farm_id, owner_subject, name, geometry_geojson)
                VALUES (%s, %s, 'owner-b', 'Cross-owner plot', '{"type":"Polygon"}'::jsonb)
                """,
                (uuid4(), farm_a),
            )

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO rootpulse_farm_operations(
                    operation_id, farm_id, plot_id, owner_subject,
                    operation_type, occurred_at
                ) VALUES (%s, %s, %s, 'owner-b', 'IRRIGATION', NOW())
                """,
                (uuid4(), farm_b, plot_a),
            )


def test_database_constraints_reject_invalid_coordinates_and_payloads(isolated_database):
    connection, migration_sql = isolated_database
    _apply(connection, migration_sql)
    farm_id = uuid4()
    connection.execute("INSERT INTO rootpulse_accounts(subject) VALUES ('owner')")
    with pytest.raises(psycopg.errors.CheckViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO rootpulse_farms(farm_id, owner_subject, name, latitude, longitude)
                VALUES (%s, 'owner', 'Invalid location', 91, 49)
                """,
                (farm_id,),
            )

    connection.execute(
        "INSERT INTO rootpulse_farms(farm_id, owner_subject, name) VALUES (%s, 'owner', 'Valid farm')",
        (farm_id,),
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        with connection.transaction():
            connection.execute(
                """
                INSERT INTO rootpulse_plots(plot_id, farm_id, owner_subject, name, geometry_geojson)
                VALUES (%s, %s, 'owner', 'Invalid geometry JSON type', '[]'::jsonb)
                """,
                (uuid4(), farm_id),
            )


def test_evidence_snapshots_are_owner_scoped_and_allow_only_one_running_per_plot(isolated_database):
    connection, migration_sql = isolated_database
    _apply(connection, migration_sql)

    farm_id, plot_id, snapshot_id = uuid4(), uuid4(), uuid4()
    connection.execute("INSERT INTO rootpulse_accounts(subject) VALUES ('owner-a'), ('owner-b')")
    connection.execute(
        """INSERT INTO rootpulse_farms(farm_id, owner_subject, name, latitude, longitude)
           VALUES (%s, 'owner-a', 'Farm A', 15.0, 49.0)""",
        (farm_id,),
    )
    connection.execute(
        """INSERT INTO rootpulse_plots(
               plot_id, farm_id, owner_subject, name, geometry_geojson
           ) VALUES (%s, %s, 'owner-a', 'Plot A', '{"type":"Polygon"}'::jsonb)""",
        (plot_id, farm_id),
    )
    connection.execute(
        """INSERT INTO rootpulse_evidence_snapshots(
               snapshot_id, farm_id, plot_id, owner_subject, assessment_date,
               trigger_type, status
           ) VALUES (%s, %s, %s, 'owner-a', DATE '2026-12-24', 'SCHEDULED', 'RUNNING')""",
        (snapshot_id, farm_id, plot_id),
    )

    with pytest.raises(psycopg.errors.UniqueViolation):
        with connection.transaction():
            connection.execute(
                """INSERT INTO rootpulse_evidence_snapshots(
                       snapshot_id, farm_id, plot_id, owner_subject, assessment_date,
                       trigger_type, status
                   ) VALUES (%s, %s, %s, 'owner-a', DATE '2026-12-24', 'SCHEDULED', 'RUNNING')""",
                (uuid4(), farm_id, plot_id),
            )

    connection.execute(
        """UPDATE rootpulse_evidence_snapshots
           SET status = 'PARTIAL', completed_at = NOW(),
               result = '{"sources":{}}'::jsonb,
               source_statuses = '{"weather":"AVAILABLE"}'::jsonb
           WHERE snapshot_id = %s""",
        (snapshot_id,),
    )
    assert connection.execute(
        "SELECT status, source_statuses->>'weather' FROM rootpulse_evidence_snapshots WHERE snapshot_id = %s",
        (snapshot_id,),
    ).fetchone() == ("PARTIAL", "AVAILABLE")

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with connection.transaction():
            connection.execute(
                """INSERT INTO rootpulse_evidence_snapshots(
                       snapshot_id, farm_id, plot_id, owner_subject, assessment_date,
                       trigger_type, status
                   ) VALUES (%s, %s, %s, 'owner-b', DATE '2026-12-24', 'ON_DEMAND', 'RUNNING')""",
                (uuid4(), farm_id, plot_id),
            )
