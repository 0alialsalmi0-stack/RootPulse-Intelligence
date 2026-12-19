"""Shared bounded retry and in-process cache for external data providers.

The cache stores validated provider payloads only in process memory. It is not
a durable/shared production cache; use a persistent cache service when the
backend deployment architecture is selected.
"""
from __future__ import annotations

import copy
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


_PROVIDER_CACHE = ProviderPayloadCache()


def cached_provider_call(provider_id: str, cache_key, ttl_seconds: float, fetcher):
    """Cache by explicit provider/product/location/period identity."""
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise ValueError("provider_id is required.")
    return _PROVIDER_CACHE.get_or_fetch(
        (provider_id, cache_key),
        ttl_seconds,
        fetcher,
    )


def clear_provider_cache():
    """Clear process cache (primarily for tests and controlled revalidation)."""
    _PROVIDER_CACHE.clear()
