import threading

import pytest
import requests

from provider_resilience import (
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

    auth = FlakySession([Response(401), Response(200)])
    result = request_with_retries(
        auth, "GET", "https://provider.example/data",
        sleep=lambda _: pytest.fail("401 must not be retried"),
    )
    assert result.status_code == 401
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
