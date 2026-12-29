"""Tests for the live-rate cache behind POST /api/profiles/{country}/refresh."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest
import redis
from fastapi.testclient import TestClient

from api import rate_cache
from api.main import app
from credit_simulator.fetcher import FetchError

client = TestClient(app)

HOUR = 3600


class FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.expiry: dict[str, int] = {}
        self.get_calls = 0

    def get(self, key):
        self.get_calls += 1
        return self.data.get(key)

    def set(self, key, value, ex):
        self.data[key] = value
        self.expiry[key] = ex


class BrokenRedis:
    def get(self, key):
        raise redis.ConnectionError("down")

    def set(self, key, value, ex):
        raise redis.ConnectionError("down")


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(rate_cache.time, "time", lambda: now[0])
    return now


@pytest.fixture
def shared(monkeypatch):
    store = FakeRedis()
    monkeypatch.setattr(rate_cache, "_shared_store", lambda: store)
    return store


def refresh(rate=None, error=None):
    """POST a refresh for FR with a stubbed source; return (response, source calls)."""
    with patch("api.rate_cache.fetch_rate") as fetch:
        fetch.return_value = rate
        fetch.side_effect = error
        return client.post("/api/profiles/FR/refresh"), fetch.call_count


def test_another_instance_reads_the_shared_rate(clock, shared):
    refresh(Decimal("0.039"))
    rate_cache.clear_memory()
    resp, calls = refresh(error=FetchError("must not be called"))
    assert resp.json() == {"country": "FR", "annual_rate_average": "0.039"}
    assert calls == 0
    assert list(shared.expiry.values()) == [rate_cache.STALE_SECONDS]


def test_rate_is_fetched_again_after_12_hours(clock, shared):
    refresh(Decimal("0.039"))
    clock[0] += 13 * HOUR
    resp, calls = refresh(Decimal("0.040"))
    assert resp.json()["annual_rate_average"] == "0.040"
    assert calls == 1


def test_last_rate_is_served_when_the_source_fails(clock, shared):
    refresh(Decimal("0.039"))
    rate_cache.clear_memory()
    clock[0] += 13 * HOUR
    shared.get_calls = 0
    resp, calls = refresh(error=FetchError("timed out"))
    assert resp.status_code == 200
    assert resp.json()["annual_rate_average"] == "0.039"
    assert calls == 1
    assert shared.get_calls == 1


def test_stale_fallback_prefers_newer_shared_entry_over_older_memory(clock, shared):
    refresh(Decimal("0.039"))
    clock[0] += 2 * 24 * HOUR
    # Simulate another instance writing a fresher rate to Redis while this instance kept 0.039.
    shared.data[f"{rate_cache._KEY_PREFIX}FR"] = f'{{"fetched_at": {clock[0]}, "rate": "0.036"}}'
    clock[0] += 24 * HOUR
    shared.get_calls = 0
    resp, calls = refresh(error=FetchError("timed out"))
    assert resp.status_code == 200
    assert resp.json()["annual_rate_average"] == "0.036"
    assert calls == 1
    assert shared.get_calls == 1


def test_a_rate_older_than_7_days_is_not_served(clock, shared):
    refresh(Decimal("0.039"))
    clock[0] += 8 * 24 * HOUR
    resp, _ = refresh(error=FetchError("timed out"))
    assert resp.status_code == 422


def test_country_without_live_source_skips_cache_and_fetcher(shared):
    with patch("api.rate_cache.fetch_rate") as fetch:
        resp = client.post("/api/profiles/BE/refresh")
    assert resp.status_code == 422
    assert shared.get_calls == 0
    fetch.assert_not_called()


def test_redis_failure_falls_back_to_the_source(monkeypatch):
    monkeypatch.setattr(rate_cache, "_shared_store", BrokenRedis)
    resp, calls = refresh(Decimal("0.039"))
    assert resp.status_code == 200
    assert calls == 1


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "{}",
        "[]",
        '{"fetched_at": 1, "rate": "x"}',
        '{"fetched_at": 1000000, "rate": "NaN"}',
        '{"fetched_at": 1000000, "rate": "Infinity"}',
        '{"fetched_at": 1000000, "rate": "-0.01"}',
        '{"fetched_at": 1000000, "rate": "1.0"}',
        '{"fetched_at": "nan", "rate": "0.039"}',
        '{"fetched_at": 1e309, "rate": "0.039"}',
    ],
)
def test_unreadable_entry_is_a_miss(clock, shared, raw):
    shared.data[f"{rate_cache._KEY_PREFIX}FR"] = raw
    assert rate_cache.lookup_rate("FR") == (None, None)


@pytest.mark.parametrize(
    ("url", "used"),
    [("", False), ("memory://", False), ("redis://localhost:6379", True), ("rediss://h:6379", True)],
)
def test_shared_store_needs_a_redis_url(monkeypatch, url, used):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("RATE_LIMIT_STORAGE_URL", url)
    assert (rate_cache._shared_store() is not None) is used


def test_old_rate_is_not_used_where_it_must_be_current(clock, shared):
    refresh(Decimal("0.039"))
    clock[0] += 13 * HOUR
    with patch("api.rate_cache.fetch_rate") as fetch:
        fetch.side_effect = FetchError("timed out")
        assert rate_cache.live_rate("FR") == Decimal("0.039")
        with pytest.raises(FetchError):
            rate_cache.live_rate("FR", allow_stale=False)
