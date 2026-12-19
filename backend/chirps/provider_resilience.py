"""Bounded provider retries and cache backends.

The default cache is process-local memory. When
ROOTPULSE_PROVIDER_CACHE_DATABASE_URL is configured, a PostgreSQL JSONB cache
is used across backend workers/instances. If PostgreSQL is unavailable, the
provider call remains available through a clearly reported in-memory fallback;
that fallback is not shared or durable.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections import OrderedDict

import requests

RETRYABLE_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}
RETRYABLE_EXCEPTIONS = (requests.Timeout, requests.ConnectionError)


def request_with_retries(
    session,
    method: str,
    url: str,
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.5,
    max_delay_seconds: float = 8.0,
    sleep=time.sleep,
    **kwargs,
):
    """Issue one bounded HTTP request with retry on transient transport/server errors."""
    if method.lower() not in {"get", "post", "head"}:
        raise ValueError("Unsupported HTTP method for provider retry.")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 5:
        raise ValueError("max_attempts must be an integer from 1 to 5.")
    if base_delay_seconds < 0 or max_delay_seconds < base_delay_seconds:
        raise ValueError("Invalid retry delay bounds.")
    caller = getattr(session, method.lower(), None)
    if not callable(caller):
        raise TypeError(f"HTTP session does not support {method.upper()}.")
    last_error = None
    for attempt in range(max_attempts):
        try:
            response = caller(url, **kwargs)
        except RETRYABLE_EXCEPTIONS as exc:
            last_error = exc
            if attempt + 1 >= max_attempts:
                raise
            delay = min(max_delay_seconds, base_delay_seconds * (2 ** attempt))
            sleep(delay)
            continue
        status = getattr(response, "status_code", 200)
        if status not in RETRYABLE_HTTP_STATUSES or attempt + 1 >= max_attempts:
            return response
        # Release streamed HTTP connections before retrying (notably Sentinel
        # asset requests); ordinary JSON clients may not expose close().
        close_response = getattr(response, "close", None)
        if callable(close_response):
            close_response()
        retry_after = None
        headers = getattr(response, "headers", {}) or {}
        try:
            retry_after = float(headers.get("Retry-After"))
        except (TypeError, ValueError):
            retry_after = None
        delay = (
            min(max_delay_seconds, max(0.0, retry_after))
            if retry_after is not None
            else min(max_delay_seconds, base_delay_seconds * (2 ** attempt))
        )
        sleep(delay)
    if last_error is not None:
        raise last_error
    raise RuntimeError("Provider retry loop ended unexpectedly.")


class ProviderPayloadCache:
    """Thread-safe, bounded, per-process TTL cache with per-key single-flight."""

    backend_name = "memory"

    def __init__(self, max_entries: int = 512, clock=time.monotonic):
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be a positive integer.")
        self.max_entries = max_entries
        self.clock = clock
        self._lock = threading.RLock()
        self._entries = OrderedDict()
        self._key_locks = {}

    def clear(self):
        with self._lock:
            self._entries.clear()
            self._key_locks.clear()

    def get(self, key):
        now = self.clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= now:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return copy.deepcopy(value)

    def set(self, key, value, ttl_seconds: float):
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")
        with self._lock:
            self._entries[key] = (self.clock() + float(ttl_seconds), copy.deepcopy(value))
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def get_or_fetch(self, key, ttl_seconds: float, fetcher):
        cached = self.get(key)
        if cached is not None:
            return cached
        with self._lock:
            slot = self._key_locks.get(key)
            if slot is None:
                slot = [threading.Lock(), 0]
                self._key_locks[key] = slot
            slot[1] += 1
            key_lock = slot[0]
        try:
            with key_lock:
                cached = self.get(key)
                if cached is not None:
                    return cached
                value = fetcher()
                # Cache only successful returned payloads; exceptions never enter cache.
                self.set(key, value, ttl_seconds)
                return copy.deepcopy(value)
        finally:
            with self._lock:
                slot[1] -= 1
                if slot[1] == 0 and self._key_locks.get(key) is slot:
                    self._key_locks.pop(key, None)


class PostgresProviderPayloadCache:
    """Shared persistent JSONB TTL cache for PostgreSQL-compatible deployments.

    Each lookup/write uses a short-lived connection. A provider outage is never
    hidden by the cache; only cache-backend failures fall back to local memory.
    Cross-instance cache misses may duplicate a provider request, but the
    primary-key upsert keeps the stored result consistent.
    """

    backend_name = "postgresql"

    def __init__(self, database_url: str, connect=None):
        if not isinstance(database_url, str) or not database_url.strip():
            raise ValueError("A PostgreSQL database URL is required.")
        self.database_url = database_url.strip()
        self._connect_override = connect
        self._fallback = ProviderPayloadCache()
        self._lock = threading.Lock()
        self._last_error = None
        self._active_backend = "unverified"

    def _connect(self):
        if self._connect_override is not None:
            return self._connect_override()
        import psycopg
        return psycopg.connect(self.database_url, connect_timeout=5)

    @staticmethod
    def _serialize_key(key):
        try:
            return json.dumps(key, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Provider cache keys must be finite JSON-compatible values.") from exc

    def _set_status(self, active_backend, error=None):
        with self._lock:
            self._active_backend = active_backend
            self._last_error = type(error).__name__ if error is not None else None

    def get_or_fetch(self, key, ttl_seconds: float, fetcher):
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")
        provider_id, provider_key = key
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id is required.")
        serialized_key = self._serialize_key(provider_key)

        # Database lookup errors degrade to process memory; fetcher exceptions do not.
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        CREATE TABLE IF NOT EXISTS rootpulse_provider_payload_cache (
                            provider_id TEXT NOT NULL,
                            cache_key TEXT NOT NULL,
                            payload JSONB NOT NULL,
                            expires_at TIMESTAMPTZ NOT NULL,
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                            PRIMARY KEY (provider_id, cache_key)
                        )
                        """
                    )
                    cursor.execute(
                        """
                        DELETE FROM rootpulse_provider_payload_cache
                        WHERE expires_at <= NOW()
                        """
                    )
                    cursor.execute(
                        """
                        SELECT payload
                        FROM rootpulse_provider_payload_cache
                        WHERE provider_id = %s
                          AND cache_key = %s
                          AND expires_at > NOW()
                        """,
                        (provider_id, serialized_key),
                    )
                    row = cursor.fetchone()
                connection.commit()
        except Exception as exc:
            self._set_status("memory_fallback", exc)
            return self._fallback.get_or_fetch(key, ttl_seconds, fetcher)

        self._set_status("postgresql")
        if row is not None:
            payload = row[0]
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    # Treat a malformed cache row as a miss and replace it.
                    payload = None
            if payload is not None:
                return copy.deepcopy(payload)

        # Keep network work outside a database transaction.
        value = fetcher()
        try:
            payload_json = json.dumps(value, separators=(",", ":"), allow_nan=False)
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO rootpulse_provider_payload_cache
                            (provider_id, cache_key, payload, expires_at, updated_at)
                        VALUES (%s, %s, %s::jsonb,
                                NOW() + (%s * INTERVAL '1 second'), NOW())
                        ON CONFLICT (provider_id, cache_key)
                        DO UPDATE SET
                            payload = EXCLUDED.payload,
                            expires_at = EXCLUDED.expires_at,
                            updated_at = NOW()
                        """,
                        (provider_id, serialized_key, payload_json, float(ttl_seconds)),
                    )
                connection.commit()
        except Exception as exc:
            # The fetched evidence remains usable, but its cache durability is not.
            self._set_status("memory_fallback", exc)
            self._fallback.set(key, value, ttl_seconds)
            return copy.deepcopy(value)

        self._set_status("postgresql")
        return copy.deepcopy(value)

    def clear(self):
        # Deliberately do not truncate a shared production cache from a test helper.
        self._fallback.clear()

    def status(self):
        with self._lock:
            return {
                "configured_backend": "postgresql",
                "active_backend": self._active_backend,
                "status": (
                    "ACTIVE" if self._active_backend == "postgresql"
                    else "NOT_YET_VERIFIED" if self._active_backend == "unverified"
                    else "DEGRADED_MEMORY_FALLBACK"
                ),
                "last_error_type": self._last_error,
                "shared_across_instances": self._active_backend == "postgresql",
            }


def _build_provider_cache():
    database_url = os.getenv("ROOTPULSE_PROVIDER_CACHE_DATABASE_URL", "").strip()
    if database_url:
        return PostgresProviderPayloadCache(database_url)
    return ProviderPayloadCache()


_PROVIDER_CACHE = _build_provider_cache()


def cached_provider_call(provider_id: str, cache_key, ttl_seconds: float, fetcher):
    """Cache by explicit provider/product/location/period identity."""
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise ValueError("provider_id is required.")
    return _PROVIDER_CACHE.get_or_fetch(
        (provider_id, cache_key),
        ttl_seconds,
        fetcher,
    )


def provider_cache_status() -> dict:
    """Expose cache configuration without disclosing connection strings."""
    if isinstance(_PROVIDER_CACHE, PostgresProviderPayloadCache):
        return _PROVIDER_CACHE.status()
    return {
        "configured_backend": "memory",
        "active_backend": "memory",
        "status": "PROCESS_LOCAL_ONLY",
        "last_error_type": None,
        "shared_across_instances": False,
    }


def clear_provider_cache():
    """Clear process-local cache (primarily for tests and controlled revalidation)."""
    _PROVIDER_CACHE.clear()
