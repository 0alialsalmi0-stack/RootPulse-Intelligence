"""Small SQLite-backed cache for validated Open-Meteo JSON responses.

The cache reuses exact provider requests only. Cache keys hash the complete
request identity (including model, coordinates, dates, variables and access
mode); raw API credentials are never stored in cache keys or payload metadata.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone


def build_response_cache_key(service: str, url: str, params: dict) -> str:
    identity = {
        "service": service,
        "url": url,
        "params": params,
    }
    encoded = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")
    return f"open_meteo:{service}:{hashlib.sha256(encoded).hexdigest()}"


def get_fresh_response(cache, key: str, now: datetime, ttl_seconds: int):
    """Return (payload, original retrieval timestamp) for a fresh cache entry."""
    if cache is None:
        return None
    try:
        entry = cache.get(key)
    except Exception:
        return None
    if not isinstance(entry, dict):
        return None
    payload = entry.get("payload")
    retrieved_text = entry.get("retrieved_at_utc")
    if not isinstance(payload, dict) or not isinstance(retrieved_text, str):
        return None
    try:
        retrieved_at = datetime.fromisoformat(retrieved_text)
    except ValueError:
        return None
    if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
        return None
    age = (now.astimezone(timezone.utc) - retrieved_at.astimezone(timezone.utc)).total_seconds()
    if age < 0 or age > ttl_seconds:
        return None
    return payload, retrieved_at.astimezone(timezone.utc).isoformat()


def store_response(cache, key: str, payload: dict, retrieved_at_utc: str) -> None:
    """Store only a JSON-safe response after the caller has fully validated it."""
    if cache is not None:
        cache.put(key, payload, retrieved_at_utc)
