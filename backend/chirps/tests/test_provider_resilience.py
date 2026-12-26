import threading
import time

import pytest
import requests

from provider_resilience import (
    PostgresProviderPayloadCache,
    ProviderPayloadCache,
    cached_provider_call,
    clear_provider_cache,
    request_with_retries,
)


class Response:
    def __init__(self, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}


class FlakySession:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def get(self, url, **kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_request_retries_transient_connection_and_http_status_only():
    sleeps = []
    session = FlakySession([
        requests.ConnectionError("network"),
        Response(503),
        Response(200),
    ])
    result = request_with_retries(
        session, "GET", "https://provider.example/data",
        sleep=sleeps.append,
    )
    assert result.status_code == 200
    assert session.calls == 3
    assert sleeps == [0.5, 1.0]


def test_request_respects_retry_after_and_does_not_retry_auth_errors():
    sleeps = []
    session = FlakySession([Response(429, {"Retry-After": "3"}), Response(200)])
    result = request_with_retries(
        session, "GET", "https://provider.example/data",
        sleep=sleeps.append,
    )
    assert result.status_code == 200
    assert sleeps == [3.0]

    for permanent_status in (401, 403):
        auth = FlakySession([Response(permanent_status), Response(200)])
        result = request_with_retries(
            auth, "GET", "https://provider.example/data",
            sleep=lambda _: pytest.fail(
                f"{permanent_status} authorization failures must not be retried"
            ),
        )
        assert result.status_code == permanent_status
        assert auth.calls == 1


def test_provider_cache_expires_copies_payload_and_does_not_cache_failures():
    clock = [10.0]
    cache = ProviderPayloadCache(clock=lambda: clock[0])
    calls = []

    def fetch():
        calls.append(1)
        return {"records": [{"value": 2}]}

    first = cache.get_or_fetch(("source", 1), 5, fetch)
    first["records"][0]["value"] = 999
    second = cache.get_or_fetch(("source", 1), 5, fetch)
    assert second["records"][0]["value"] == 2
    assert len(calls) == 1

    clock[0] = 16.0
    cache.get_or_fetch(("source", 1), 5, fetch)
    assert len(calls) == 2

    with pytest.raises(RuntimeError):
        cache.get_or_fetch(("failed",), 5, lambda: (_ for _ in ()).throw(RuntimeError("fail")))
    cache.get_or_fetch(("failed",), 5, fetch)
    assert len(calls) == 3


def test_global_provider_cache_uses_provider_and_product_key():
    clear_provider_cache()
    calls = []
    one = cached_provider_call("SMAP", ("daily", 15.5, 48.2), 60, lambda: calls.append(1) or {"v": 1})
    two = cached_provider_call("SMAP", ("daily", 15.5, 48.2), 60, lambda: calls.append(2) or {"v": 2})
    other = cached_provider_call("GPM", ("daily", 15.5, 48.2), 60, lambda: calls.append(3) or {"v": 3})
    assert one == two == {"v": 1}
    assert other == {"v": 3}
    assert calls == [1, 3]
    clear_provider_cache()


def test_provider_cache_single_flight_prevents_duplicate_concurrent_fetches():
    from concurrent.futures import ThreadPoolExecutor
    import time

    cache = ProviderPayloadCache()
    calls = []

    def fetch():
        calls.append(1)
        time.sleep(0.05)
        return {"payload": "shared"}

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(
            lambda _: cache.get_or_fetch(("same",), 30, fetch),
            range(6),
        ))
    assert calls == [1]
    assert all(result == {"payload": "shared"} for result in results)


class FakePostgresStore:
    def __init__(self):
        self.rows = {}


class FakePostgresCursor:
    def __init__(self, store):
        self.store = store
        self.row = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, params=None):
        normalized = " ".join(query.split()).upper()
        if normalized.startswith("CREATE TABLE") or normalized.startswith("DELETE FROM ROOTPULSE_PROVIDER_PAYLOAD_CACHE"):
            return
        if normalized.startswith("SELECT PAYLOAD"):
            provider_id, cache_key = params
            record = self.store.rows.get((provider_id, cache_key))
            self.row = (
                (record["payload"],)
                if record and record["expires_at"] > time.time()
                else None
            )
            return
        if normalized.startswith("INSERT INTO ROOTPULSE_PROVIDER_PAYLOAD_CACHE"):
            import json
            provider_id, cache_key, payload_json, ttl = params
            self.store.rows[(provider_id, cache_key)] = {
                "payload": json.loads(payload_json),
                "expires_at": time.time() + float(ttl),
            }
            return
        raise AssertionError(f"Unexpected SQL: {query}")

    def fetchone(self):
        return self.row


class FakePostgresConnection:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return FakePostgresCursor(self.store)

    def commit(self):
        return None


def test_postgres_cache_is_shared_between_cache_instances():
    store = FakePostgresStore()
    connect = lambda: FakePostgresConnection(store)
    first_cache = PostgresProviderPayloadCache("postgresql://test", connect=connect)
    second_cache = PostgresProviderPayloadCache("postgresql://test", connect=connect)
    assert first_cache.status()["status"] == "NOT_YET_VERIFIED"
    calls = []

    first = first_cache.get_or_fetch(
        ("nasa_power_daily", (14.5, 49.1, "2026-12-01", "2026-12-03")),
        600,
        lambda: calls.append("first") or {"records": [{"rain_mm": 1.2}]},
    )
    second = second_cache.get_or_fetch(
        ("nasa_power_daily", (14.5, 49.1, "2026-12-01", "2026-12-03")),
        600,
        lambda: calls.append("second") or {"records": [{"rain_mm": 99.0}]},
    )

    assert first == second == {"records": [{"rain_mm": 1.2}]}
    assert calls == ["first"]
    assert first_cache.status()["shared_across_instances"] is True


def test_postgres_cache_fails_open_to_memory_but_reports_degraded_state():
    calls = []

    def unavailable_database():
        raise OSError("database unavailable")

    cache = PostgresProviderPayloadCache(
        "postgresql://test",
        connect=unavailable_database,
    )
    key = ("gpm_imerg_final_daily_v07", (15.0, 48.0, "2026-12-01"))
    first = cache.get_or_fetch(
        key, 60, lambda: calls.append("first") or {"value": 3}
    )
    second = cache.get_or_fetch(
        key, 60, lambda: calls.append("second") or {"value": 4}
    )

    assert first == second == {"value": 3}
    assert calls == ["first"]
    status = cache.status()
    assert status["status"] == "DEGRADED_MEMORY_FALLBACK"
    assert status["active_backend"] == "memory_fallback"
    assert status["last_error_type"] == "OSError"


def test_postgres_cache_does_not_swallow_provider_fetch_errors():
    store = FakePostgresStore()
    cache = PostgresProviderPayloadCache(
        "postgresql://test",
        connect=lambda: FakePostgresConnection(store),
    )

    with pytest.raises(RuntimeError, match="provider failure"):
        cache.get_or_fetch(
            ("source", ("key",)),
            30,
            lambda: (_ for _ in ()).throw(RuntimeError("provider failure")),
        )
    assert store.rows == {}


def test_retry_closes_discarded_response_before_retrying():
    class ClosableResponse(Response):
        def __init__(self, status=200):
            super().__init__(status)
            self.closed = False

        def close(self):
            self.closed = True

    first = ClosableResponse(503)
    second = ClosableResponse(200)
    session = FlakySession([first, second])
    result = request_with_retries(
        session,
        "GET",
        "https://provider.example/stream",
        sleep=lambda _: None,
    )

    assert result is second
    assert first.closed is True
    assert second.closed is False
