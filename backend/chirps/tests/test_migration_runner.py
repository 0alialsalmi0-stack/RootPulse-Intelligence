from datetime import datetime, timezone
from pathlib import Path

import pytest

import scripts.migrate_farmer_database as migration_runner


class FakeCursor:
    def __init__(self, rows=None, row=None):
        self._rows = rows or []
        self._row = row

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class FakeConnection:
    def __init__(self):
        self.executed_migrations = []
        self.ledger = set()
        self.locked = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, params=None):
        normalized = " ".join(query.split()).upper()
        if normalized.startswith("SELECT PG_ADVISORY_LOCK"):
            self.locked = True
            return FakeCursor()
        if normalized.startswith("SELECT PG_ADVISORY_UNLOCK"):
            self.locked = False
            return FakeCursor()
        if "INSERT INTO ROOTPULSE_SCHEMA_MIGRATIONS" in normalized:
            if "'2026_12_21_001'" in normalized:
                self.ledger.add("2026_12_21_001")
                self.executed_migrations.append("2026_12_21_001")
            elif "'2026_12_24_001'" in normalized:
                self.ledger.add("2026_12_24_001")
                self.executed_migrations.append("2026_12_24_001")
            else:
                raise AssertionError("Unexpected migration SQL was executed.")
            return FakeCursor()
        if normalized.startswith("SELECT VERSION, APPLIED_AT"):
            version = params[0]
            if version not in self.ledger:
                return FakeCursor(row=None)
            return FakeCursor(
                row=(version, datetime(2026, 12, 26, tzinfo=timezone.utc))
            )
        if normalized.startswith("SELECT VERSION FROM ROOTPULSE_SCHEMA_MIGRATIONS"):
            return FakeCursor(rows=[(v,) for v in sorted(self.ledger)])
        raise AssertionError(f"Unexpected SQL statement: {query}")


def test_migration_runner_applies_both_migrations_in_dependency_order(monkeypatch, capsys):
    connection = FakeConnection()
    calls = []

    def fake_connect(dsn, *, autocommit, connect_timeout):
        calls.append((dsn, autocommit, connect_timeout))
        return connection

    monkeypatch.setenv("ROOTPULSE_FARM_DATABASE_URL", "postgresql://test-placeholder")
    monkeypatch.setattr(migration_runner.psycopg, "connect", fake_connect)

    assert migration_runner.main() == 0

    assert calls == [("postgresql://test-placeholder", True, 10)]
    assert connection.executed_migrations == [
        "2026_12_21_001",
        "2026_12_24_001",
    ]
    assert connection.ledger == {"2026_12_21_001", "2026_12_24_001"}
    assert connection.locked is False
    output = capsys.readouterr().out
    assert "Applied/verified 2026_12_21_001" in output
    assert "Applied/verified 2026_12_24_001" in output


def test_migration_runner_fails_closed_without_database_url(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)

    with pytest.raises(SystemExit, match="no migration was run"):
        migration_runner.main()


def test_migration_runner_declares_second_migration_after_base_schema():
    assert migration_runner.MIGRATIONS == (
        ("2026_12_21_001", "2026_12_21_001_persistent_farm_records.sql"),
        ("2026_12_24_001", "2026_12_24_001_evidence_snapshots.sql"),
    )


def test_staging_migration_workflow_uses_staging_database_secret_only():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (
        repository_root / ".github" / "workflows" / "supabase-farmer-db-migration.yml"
    ).read_text(encoding="utf-8")

    assert "confirm == 'APPLY_STAGING'" in workflow
    assert "environment: staging" in workflow
    assert "secrets.ROOTPULSE_STAGING_FARM_DATABASE_URL" in workflow
    assert "secrets.ROOTPULSE_FARM_DATABASE_URL" not in workflow
    assert "GITHUB_REF" in workflow
    assert "EXPECTED_BRANCH_1: phase-01/1-4-licensing-staging-readiness-2026-12-26" in workflow
    assert "EXPECTED_BRANCH_2: phase-01/easyfield-location-review-2026-12-27" in workflow
    assert '"refs/heads/${EXPECTED_BRANCH_1}"' in workflow
    assert '"refs/heads/${EXPECTED_BRANCH_2}"' in workflow
