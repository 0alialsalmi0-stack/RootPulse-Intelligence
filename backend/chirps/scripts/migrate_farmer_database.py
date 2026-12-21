"""Apply the controlled farmer-data PostgreSQL migration.

Usage (from backend/chirps):
    python scripts/migrate_farmer_database.py

This is an explicit deployment command; the API never runs migrations on startup.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg


def main() -> int:
    dsn = os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit("ROOTPULSE_FARM_DATABASE_URL is required; no migration was run.")

    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "2026_12_21_001_persistent_farm_records.sql"
    )
    sql = migration.read_text(encoding="utf-8")

    # Session-level advisory lock prevents two deploy jobs applying the same
    # schema migration concurrently. The migration owns its explicit transaction.
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as conn:
        conn.execute("SELECT pg_advisory_lock(728194620)")
        try:
            conn.execute(sql)
            row = conn.execute(
                "SELECT version, applied_at FROM rootpulse_schema_migrations WHERE version = %s",
                ("2026_12_21_001",),
            ).fetchone()
            if row is None:
                raise RuntimeError("Migration completed without its ledger record.")
            print(f"Applied/verified {row[0]} at {row[1].isoformat()}")
        finally:
            conn.execute("SELECT pg_advisory_unlock(728194620)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
