"""Apply the ordered, explicit farmer-data PostgreSQL migrations.

Usage (from backend/chirps):
    python scripts/migrate_farmer_database.py

This command is intentionally separate from API startup. It applies the base
farmer-store schema first, then crop-independent evidence snapshots, and checks
the migration ledger for both versions.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg


MIGRATIONS = (
    (
        "2026_12_21_001",
        "2026_12_21_001_persistent_farm_records.sql",
    ),
    (
        "2026_12_24_001",
        "2026_12_24_001_evidence_snapshots.sql",
    ),
)


def main() -> int:
    dsn = os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit(
            "ROOTPULSE_FARM_DATABASE_URL is required; no migration was run."
        )

    migration_dir = Path(__file__).resolve().parents[1] / "migrations"

    # One session-level advisory lock serializes the whole ordered migration
    # chain, not each file independently. Each SQL file owns its transaction.
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as conn:
        conn.execute("SELECT pg_advisory_lock(728194620)")
        try:
            for version, filename in MIGRATIONS:
                migration_path = migration_dir / filename
                sql = migration_path.read_text(encoding="utf-8")
                conn.execute(sql)

                row = conn.execute(
                    """
                    SELECT version, applied_at
                    FROM rootpulse_schema_migrations
                    WHERE version = %s
                    """,
                    (version,),
                ).fetchone()
                if row is None:
                    raise RuntimeError(
                        f"Migration {version} completed without its ledger record."
                    )
                print(f"Applied/verified {row[0]} at {row[1].isoformat()}")

            expected_versions = tuple(version for version, _ in MIGRATIONS)
            rows = conn.execute(
                """
                SELECT version
                FROM rootpulse_schema_migrations
                WHERE version = ANY(%s)
                ORDER BY version
                """,
                (list(expected_versions),),
            ).fetchall()
            found_versions = {row[0] for row in rows}
            missing_versions = [
                version for version in expected_versions
                if version not in found_versions
            ]
            if missing_versions:
                raise RuntimeError(
                    "Required farmer database migrations are missing: "
                    + ", ".join(missing_versions)
                )
        finally:
            conn.execute("SELECT pg_advisory_unlock(728194620)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
