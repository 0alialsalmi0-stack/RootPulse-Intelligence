"""Real PostgreSQL integration tests for the shared provider payload cache.

Run with ROOTPULSE_TEST_POSTGRES_URL pointing to a disposable PostgreSQL database.
"""
from __future__ import annotations

import os
import time
from uuid import uuid4

import psycopg
import pytest

from provider_resilience import PostgresProviderPayloadCache


@pytest.fixture
def database_url():
    value = os.getenv("ROOTPULSE_TEST_POSTGRES_URL", "").strip()
    if not value:
        pytest.skip("ROOTPULSE_TEST_POSTGRES_URL is not configured.")
    return value


@pytest.fixture
def provider_id(database_url):
    value = f"postgres-cache-integration-{uuid4().hex}"
    yield value
    with psycopg.connect(database_url, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM rootpulse_provider_payload_cache WHERE provider_id = %s",
                (value,),
            )


def test_real_postgres_cache_is_shared_across_independent_instances(database_url, provider_id):
    first_cache = PostgresProviderPayloadCache(database_url)
    second_cache = PostgresProviderPayloadCache(database_url)
    key = (provider_id, ("SMAP_L4", "root_zone_0_100cm", 14.5, 49.1, "2026-12-01"))
    calls = []

    assert first_cache.status()["status"] == "NOT_YET_VERIFIED"

    first = first_cache.get_or_fetch(
        key,
        60,
        lambda: calls.append("first") or {
            "value_m3_m3": 0.214,
            "units": "m3/m3",
            "source": "NASA_SM​​AP_L4",
        },
    )
    second = second_cache.get_or_fetch(
        key,
        60,
        lambda: calls.append("second") or {"value_m3_m3": 0.999},
    )

    assert first == second
    assert first["value_m3_m3"] == pytest.approx(0.214)
    assert calls == ["first"]
    assert first_cache.status()["status"] == "ACTIVE"
    assert first_cache.status()["shared_across_instances"] is True
    assert second_cache.status()["shared_across_instances"] is True

    with psycopg.connect(database_url, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT jsonb_typeof(payload), expires_at > NOW()
                FROM rootpulse_provider_payload_cache
                WHERE provider_id = %s
                """,
                (provider_id,),
            )
            row = cursor.fetchone()
    assert row == ("object", True)


def test_real_postgres_cache_refetches_after_ttl_expiry(database_url, provider_id):
    first_cache = PostgresProviderPayloadCache(database_url)
    second_cache = PostgresProviderPayloadCache(database_url)
    key = (provider_id, ("CHIRPS_V3", 15.0, 48.0, "2026-12-01"))
    calls = []

    first = first_cache.get_or_fetch(
        key, 0.05, lambda: calls.append("first") or {"rain_mm": 1.0}
    )
    time.sleep(0.12)
    second = second_cache.get_or_fetch(
        key, 60, lambda: calls.append("second") or {"rain_mm": 2.0}
    )

    assert first == {"rain_mm": 1.0}
    assert second == {"rain_mm": 2.0}
    assert calls == ["first", "second"]


def test_real_postgres_null_json_payload_is_treated_as_cache_miss(database_url, provider_id):
    cache = PostgresProviderPayloadCache(database_url)
    key = (provider_id, ("null-payload", "test"))
    cache.get_or_fetch(key, 60, lambda: {"primed": True})

    serialized_key = cache._serialize_key(key[1])
    with psycopg.connect(database_url, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE rootpulse_provider_payload_cache
                SET payload = 'null'::jsonb, expires_at = NOW() + INTERVAL '1 hour'
                WHERE provider_id = %s AND cache_key = %s
                """,
                (provider_id, serialized_key),
            )

    replacement = cache.get_or_fetch(
        key, 60, lambda: {"recovered_from_null_cache_row": True}
    )
    assert replacement == {"recovered_from_null_cache_row": True}
