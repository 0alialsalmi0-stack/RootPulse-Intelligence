"""PostgreSQL integration tests for the farmer store API's persistence layer."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest

import farmer_store


@pytest.fixture
def farmer_database(monkeypatch):
    base_dsn = os.getenv("ROOTPULSE_TEST_POSTGRES_URL", "").strip()
    if not base_dsn:
        pytest.skip("ROOTPULSE_TEST_POSTGRES_URL is not configured.")

    schema = "rp_store_test_" + uuid4().hex
    migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    migrations = [
        (migration_dir / "2026_12_21_001_persistent_farm_records.sql").read_text(
            encoding="utf-8"
        ),
        (migration_dir / "2026_12_24_001_evidence_snapshots.sql").read_text(
            encoding="utf-8"
        ),
    ]

    with psycopg.connect(base_dsn, autocommit=True, connect_timeout=5) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
        conn.execute(f'SET search_path TO "{schema}"')
        try:
            for migration in migrations:
                conn.execute(migration)
            parts = urlsplit(base_dsn)
            query = parts.query
            if "options=" in query:
                raise AssertionError("Test DSN must not predefine libpq options.")
            options = quote(f"-c search_path={schema}", safe="")
            query = f"{query}&options={options}" if query else f"options={options}"
            isolated_dsn = urlunsplit((
                parts.scheme, parts.netloc, parts.path, query, parts.fragment,
            ))
            monkeypatch.setenv("ROOTPULSE_FARM_DATABASE_URL", isolated_dsn)
            yield
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [44.0, 15.0],
        [44.01, 15.0],
        [44.01, 15.01],
        [44.0, 15.01],
        [44.0, 15.0],
    ]],
}


def test_farm_upsert_is_idempotent_and_owner_scoped(farmer_database):
    first = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="mobile-farm-1",
    )
    second = farmer_store.create_farm(
        "owner-a", name="Farm A renamed", latitude=15.1, longitude=44.1,
        timezone="Asia/Aden", client_farm_id="mobile-farm-1",
    )
    assert first["farm_id"] == second["farm_id"]
    assert second["name"] == "Farm A renamed"
    assert len(farmer_store.list_farms("owner-a")) == 1
    assert farmer_store.list_farms("owner-b") == []


def test_plot_persistence_and_cross_owner_reads_are_blocked(farmer_database):
    farm = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone=None, client_farm_id="farm-a",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="North plot",
        geometry_geojson=POLYGON, crop_code="coffee",
        planting_date=None, area_m2=1000.0, client_plot_id="plot-1",
    )
    assert plot["name"] == "North plot"
    assert len(farmer_store.list_plots("owner-a", farm["farm_id"])) == 1

    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.list_plots("owner-b", farm["farm_id"])

    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.create_plot(
            "owner-b", farm["farm_id"], name="Cross-owner plot",
            geometry_geojson=POLYGON, crop_code=None,
            planting_date=None, area_m2=None, client_plot_id="foreign-plot",
        )


def test_missing_farm_database_fails_closed(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_FARM_DATABASE_URL", raising=False)
    with pytest.raises(farmer_store.FarmStoreNotConfigured):
        farmer_store.list_farms("owner-a")


def test_field_operations_and_assessment_history_are_persisted_and_owner_scoped(farmer_database):
    from datetime import date, datetime, timezone

    farm = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="farm-history",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Coffee plot",
        geometry_geojson=POLYGON, crop_code="coffee",
        planting_date=None, area_m2=1200.0, client_plot_id="plot-history",
    )
    operation = farmer_store.create_operation(
        "owner-a", farm["farm_id"], plot_id=plot["plot_id"],
        operation_type="IRRIGATION",
        occurred_at=datetime(2026, 12, 20, 8, tzinfo=timezone.utc),
        payload={"quantity_basis": "MEASURED", "water_depth_mm": 12.5},
    )
    assert operation["operation_type"] == "IRRIGATION"
    operations = farmer_store.list_operations("owner-a", farm["farm_id"])
    assert len(operations) == 1
    assert operations[0]["operation_id"] == str(operation["operation_id"])
    assert operations[0]["type"] == "IRRIGATION"
    assert operations[0]["water_depth_mm"] == 12.5
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.list_operations("owner-b", farm["farm_id"])

    saved = farmer_store.create_assessment(
        "owner-a", farm["farm_id"], plot["plot_id"],
        assessment_date=date(2026, 12, 21), status="PARTIAL",
        request_id="req-test-1",
        result={"assessment_status": "DEFERRED", "operational_recommendation_allowed": False},
        provenance={"source_statuses": {"weather": "AVAILABLE"}},
    )
    history = farmer_store.list_assessments("owner-a", farm["farm_id"], plot["plot_id"])
    assert len(history) == 1
    assert history[0]["assessment_id"] == saved["assessment_id"]
    assert history[0]["status"] == "PARTIAL"
    assert history[0]["result"]["operational_recommendation_allowed"] is False
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.list_assessments("owner-b", farm["farm_id"])


def test_operation_and_assessment_payloads_reject_non_finite_values(farmer_database):
    from datetime import date, datetime, timezone

    farm = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="farm-invalid-payload",
    )
    with pytest.raises(ValueError, match="finite JSON"):
        farmer_store.create_operation(
            "owner-a", farm["farm_id"], plot_id=None,
            operation_type="FIELD_OBSERVATION",
            occurred_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            payload={"reading": float("nan")},
        )
    with pytest.raises(ValueError, match="finite JSON"):
        farmer_store.create_assessment(
            "owner-a", farm["farm_id"], uuid4(),
            assessment_date=date(2026, 12, 21), status="PARTIAL",
            request_id=None, result={"value": float("inf")}, provenance={},
        )


def test_farm_and_plot_updates_and_soft_archival_preserve_history(farmer_database):
    from datetime import datetime, timezone
    farm = farmer_store.create_farm(
        "owner-a", name="Original name", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="farm-update",
    )
    updated_farm = farmer_store.update_farm(
        "owner-a", farm["farm_id"], {"name": "Updated name", "latitude": 15.2, "longitude": 44.2},
    )
    assert updated_farm["name"] == "Updated name"
    assert updated_farm["latitude"] == pytest.approx(15.2)

    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Original plot",
        geometry_geojson=POLYGON, crop_code="coffee",
        planting_date=None, area_m2=1000.0, client_plot_id="plot-update",
    )
    updated_plot = farmer_store.update_plot(
        "owner-a", farm["farm_id"], plot["plot_id"],
        {"name": "Updated plot", "crop_code": "sorghum"},
    )
    assert updated_plot["name"] == "Updated plot"
    assert updated_plot["crop_code"] == "sorghum"

    farmer_store.archive_plot("owner-a", farm["farm_id"], plot["plot_id"])
    assert farmer_store.list_plots("owner-a", farm["farm_id"]) == []
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.get_plot("owner-a", farm["farm_id"], plot["plot_id"])

    farmer_store.archive_farm("owner-a", farm["farm_id"])
    assert farmer_store.list_farms("owner-a") == []
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.get_farm("owner-a", farm["farm_id"])
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.create_plot(
            "owner-a", farm["farm_id"], name="Blocked plot",
            geometry_geojson=POLYGON, crop_code=None,
            planting_date=None, area_m2=None, client_plot_id="blocked-plot",
        )
    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.create_operation(
            "owner-a", farm["farm_id"], plot_id=None,
            operation_type="FIELD_OBSERVATION",
            occurred_at=datetime.now(timezone.utc),
            payload={},
        )



def test_operation_replay_with_same_client_id_is_idempotent_and_conflicts_are_rejected(farmer_database):
    from datetime import datetime, timezone

    farm = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="farm-operation-idempotency",
    )
    client_id = uuid4()
    occurred_at = datetime(2026, 12, 21, 8, tzinfo=timezone.utc)
    payload = {"quantity_basis": "MEASURED", "water_depth_mm": 8.5}
    first = farmer_store.create_operation(
        "owner-a", farm["farm_id"], plot_id=None,
        operation_type="IRRIGATION", occurred_at=occurred_at,
        payload=payload, client_operation_id=client_id,
    )
    replay = farmer_store.create_operation(
        "owner-a", farm["farm_id"], plot_id=None,
        operation_type="IRRIGATION", occurred_at=occurred_at,
        payload=payload, client_operation_id=client_id,
    )
    assert first["operation_id"] == replay["operation_id"] == client_id
    assert len(farmer_store.list_operations("owner-a", farm["farm_id"])) == 1

    with pytest.raises(farmer_store.FarmRecordConflict):
        farmer_store.create_operation(
            "owner-a", farm["farm_id"], plot_id=None,
            operation_type="IRRIGATION", occurred_at=occurred_at,
            payload={"quantity_basis": "MEASURED", "water_depth_mm": 9.0},
            client_operation_id=client_id,
        )

    other_farm = farmer_store.create_farm(
        "owner-b", name="Farm B", latitude=15.1, longitude=44.1,
        timezone="Asia/Aden", client_farm_id="farm-operation-owner-b",
    )
    with pytest.raises(farmer_store.FarmRecordConflict):
        farmer_store.create_operation(
            "owner-b", other_farm["farm_id"], plot_id=None,
            operation_type="IRRIGATION", occurred_at=occurred_at,
            payload=payload, client_operation_id=client_id,
        )


def test_crop_independent_evidence_snapshot_persists_payload_and_owner_scope(farmer_database):
    from datetime import date
    from uuid import uuid4

    farm = farmer_store.create_farm(
        "owner-a", name="Farm without crop classification",
        latitude=15.0, longitude=44.0, timezone="Asia/Aden",
        client_farm_id="farm-evidence-no-crop",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Unclassified plot",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=900.0, client_plot_id="plot-evidence-no-crop",
    )

    started = farmer_store.start_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"],
        assessment_date=date(2026, 12, 24),
        trigger_type="ON_DEMAND",
        request_id="evidence-request-001",
    )
    snapshot_id = started["snapshot_id"]
    result = {
        "crop_code": None,
        "sources": {
            "weather": {"status": "AVAILABLE", "provider": "Open-Meteo"},
            "sentinel2": {"status": "NO_VALID_DATA"},
        },
        "operational_recommendation_allowed": False,
    }
    source_statuses = {
        "weather": "AVAILABLE",
        "sentinel2": "NO_VALID_DATA",
    }
    completed = farmer_store.complete_evidence_snapshot(
        "owner-a", snapshot_id,
        status="PARTIAL", result=result,
        source_statuses=source_statuses,
    )

    assert completed["status"] == "PARTIAL"
    assert completed["source_statuses"] == source_statuses
    detail = farmer_store.get_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"], snapshot_id
    )
    assert detail["result"]["crop_code"] is None
    assert detail["result"]["operational_recommendation_allowed"] is False
    assert detail["source_statuses"]["sentinel2"] == "NO_VALID_DATA"

    history = farmer_store.list_evidence_snapshots(
        "owner-a", farm["farm_id"], plot["plot_id"], limit=5
    )
    assert len(history) == 1
    assert history[0]["snapshot_id"] == snapshot_id

    with pytest.raises(farmer_store.FarmRecordNotFound):
        farmer_store.get_evidence_snapshot(
            "owner-b", farm["farm_id"], plot["plot_id"], snapshot_id
        )


def test_scheduled_evidence_claims_are_atomic_and_do_not_repeat_active_plots(farmer_database):
    farm_a = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="scheduler-farm-a",
    )
    farm_b = farmer_store.create_farm(
        "owner-a", name="Farm B", latitude=15.2, longitude=44.2,
        timezone="Asia/Aden", client_farm_id="scheduler-farm-b",
    )
    plot_a = farmer_store.create_plot(
        "owner-a", farm_a["farm_id"], name="Plot A",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=1000.0, client_plot_id="scheduler-plot-a",
    )
    plot_b = farmer_store.create_plot(
        "owner-a", farm_b["farm_id"], name="Plot B",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=1000.0, client_plot_id="scheduler-plot-b",
    )

    first = farmer_store.claim_due_evidence_refresh_targets(limit=1, min_interval_hours=24)
    second = farmer_store.claim_due_evidence_refresh_targets(limit=1, min_interval_hours=24)
    third = farmer_store.claim_due_evidence_refresh_targets(limit=1, min_interval_hours=24)

    assert len(first) == 1
    assert len(second) == 1
    assert first[0]["plot_id"] != second[0]["plot_id"]
    assert third == []
    assert {first[0]["plot_id"], second[0]["plot_id"]} == {
        plot_a["plot_id"], plot_b["plot_id"],
    }
    assert all(item["crop_code"] is None for item in first + second)
    assert all(item["snapshot_id"] for item in first + second)


def test_farmer_database_readiness_requires_and_reports_evidence_snapshot_migration(farmer_database):
    readiness = farmer_store.farmer_database_readiness()

    assert readiness["ready"] is True
    assert readiness["schema_ready"] is True
    assert readiness["migration_version"] == "2026_12_21_001"
    assert readiness["latest_migration_version"] == "2026_12_24_001"


def test_only_one_running_snapshot_per_plot_and_conflict_is_explicit(farmer_database):
    from datetime import date

    farm = farmer_store.create_farm(
        "owner-a", name="Farm A", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="farm-single-running",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Single-run plot",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=1000.0, client_plot_id="plot-single-running",
    )

    first = farmer_store.start_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"],
        assessment_date=date(2026, 12, 24), trigger_type="ON_DEMAND",
    )
    with pytest.raises(farmer_store.FarmRecordConflict):
        farmer_store.start_evidence_snapshot(
            "owner-a", farm["farm_id"], plot["plot_id"],
            assessment_date=date(2026, 12, 24), trigger_type="ON_DEMAND",
        )

    farmer_store.complete_evidence_snapshot(
        "owner-a", first["snapshot_id"], status="FAILED",
        result={}, source_statuses={"_collection": "FAILED"},
        error_code="TEST_FAILURE",
    )
    second = farmer_store.start_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"],
        assessment_date=date(2026, 12, 24), trigger_type="ON_DEMAND",
    )
    assert second["snapshot_id"] != first["snapshot_id"]

def test_evidence_snapshot_migration_is_idempotent(farmer_database):
    """Reapplying the evidence migration must preserve schema and a single ledger row."""
    import os
    from pathlib import Path

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "2026_12_24_001_evidence_snapshots.sql"
    )
    migration = migration_path.read_text(encoding="utf-8")
    dsn = os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    assert dsn

    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        conn.execute(migration)
        conn.execute(migration)
        row = conn.execute(
            "SELECT COUNT(*) FROM rootpulse_schema_migrations WHERE version = %s",
            ("2026_12_24_001",),
        ).fetchone()

    assert row[0] == 1
    readiness = farmer_store.farmer_database_readiness()
    assert readiness["ready"] is True
    assert readiness["migration_version"] == "2026_12_21_001"
    assert readiness["latest_migration_version"] == "2026_12_24_001"


def test_scheduled_claim_skips_a_plot_locked_by_another_worker(farmer_database):
    """SKIP LOCKED must avoid blocking a scheduler worker on a claimed plot row."""
    import os
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    farm = farmer_store.create_farm(
        "owner-a", name="Locked farm", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="scheduler-locked-farm",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Locked plot",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=1000.0, client_plot_id="scheduler-locked-plot",
    )
    dsn = os.getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    assert dsn

    with psycopg.connect(dsn, connect_timeout=5) as lock_connection:
        lock_connection.execute(
            "SELECT plot_id FROM rootpulse_plots WHERE plot_id = %s FOR UPDATE",
            (plot["plot_id"],),
        ).fetchone()

        started = threading.Event()

        def claim():
            started.set()
            return farmer_store.claim_due_evidence_refresh_targets(
                limit=1, min_interval_hours=24
            )

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(claim)
            assert started.wait(timeout=2)
            time.sleep(1.0)
            completed_without_waiting = future.done()
            lock_connection.rollback()
            claimed = future.result(timeout=5)

    assert completed_without_waiting is True
    assert claimed == []


def test_abandoned_running_snapshot_is_marked_failed_with_safe_code(farmer_database):
    from datetime import date
    from uuid import uuid4

    farm = farmer_store.create_farm(
        "owner-a", name="Abandoned farm", latitude=15.0, longitude=44.0,
        timezone="Asia/Aden", client_farm_id="scheduler-abandoned-farm",
    )
    plot = farmer_store.create_plot(
        "owner-a", farm["farm_id"], name="Abandoned plot",
        geometry_geojson=POLYGON, crop_code=None,
        planting_date=None, area_m2=1000.0, client_plot_id="scheduler-abandoned-plot",
    )
    snapshot = farmer_store.start_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"],
        assessment_date=date(2026, 12, 26), trigger_type="SCHEDULED",
    )

    dsn = __import__("os").getenv("ROOTPULSE_FARM_DATABASE_URL", "").strip()
    assert dsn
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute(
            """UPDATE rootpulse_evidence_snapshots
               SET started_at = NOW() - INTERVAL '3 hours'
               WHERE snapshot_id = %s""",
            (snapshot["snapshot_id"],),
        )

    assert farmer_store.claim_due_evidence_refresh_targets(
        limit=1, min_interval_hours=24
    ) == []
    saved = farmer_store.get_evidence_snapshot(
        "owner-a", farm["farm_id"], plot["plot_id"], snapshot["snapshot_id"]
    )
    assert saved["status"] == "FAILED"
    assert saved["error_code"] == "STALE_RUN_ABANDONED"

