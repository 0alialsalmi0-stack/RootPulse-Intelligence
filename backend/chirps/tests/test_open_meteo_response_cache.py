from datetime import datetime, timedelta, timezone

from open_meteo_response_cache import (
    build_response_cache_key,
    get_fresh_response,
)


class MemoryCache:
    def __init__(self, entry):
        self.entry = entry

    def get(self, key):
        return self.entry


NOW = datetime(2026, 12, 17, 2, 0, tzinfo=timezone.utc)


def test_cache_key_changes_when_any_request_identity_changes():
    base = {
        "latitude": 15.3,
        "longitude": 49.1,
        "start_date": "2026-12-01",
        "end_date": "2026-12-02",
        "models": "era5_seamless",
    }
    same = dict(base)
    changed = {**base, "models": "ecmwf_ifs"}

    assert build_response_cache_key("historical", "https://example.test", base) == (
        build_response_cache_key("historical", "https://example.test", same)
    )
    assert build_response_cache_key("historical", "https://example.test", base) != (
        build_response_cache_key("historical", "https://example.test", changed)
    )


def test_cache_entry_is_rejected_after_ttl():
    retrieved = (NOW - timedelta(days=8)).isoformat()
    cache = MemoryCache({
        "payload": {"daily": {"time": ["2026-12-01"]}},
        "retrieved_at_utc": retrieved,
    })

    assert get_fresh_response(cache, "key", NOW, 7 * 24 * 60 * 60) is None


def test_cache_entry_with_future_timestamp_is_rejected():
    cache = MemoryCache({
        "payload": {"daily": {"time": ["2026-12-01"]}},
        "retrieved_at_utc": (NOW + timedelta(minutes=1)).isoformat(),
    })

    assert get_fresh_response(cache, "key", NOW, 3600) is None


def test_cache_entry_without_timezone_is_rejected():
    cache = MemoryCache({
        "payload": {"daily": {"time": ["2026-12-01"]}},
        "retrieved_at_utc": "2026-12-17T02:00:00",
    })

    assert get_fresh_response(cache, "key", NOW, 3600) is None
