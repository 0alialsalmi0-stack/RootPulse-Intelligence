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
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "2026_12_21_001_persistent_farm_records.sql"
    ).read_text(encoding="utf-8")

    with psycopg.connect(base_dsn, autocommit=True, connect_timeout=5) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
        conn.execute(f'SET search_path TO "{schema}"')
        try:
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
