"""Cache of live mortgage rates, shared between serverless instances through Redis.

The sources publish weekly or monthly, but can take many seconds to answer. Entries
live in this process and, when the rate limiter has a Redis URL, in Redis too. Redis
is best effort here: if it fails, the caller fetches from the source as if nothing
was cached.
"""
from __future__ import annotations

import functools
import json
import logging
import math
import time
from decimal import Decimal, InvalidOperation

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from credit_simulator.fetcher import FetchError, fetch_rate

from .limiter import _storage_uri

logger = logging.getLogger(__name__)

FRESH_SECONDS = 12 * 3600
# How long an entry may still be served when the source fails.
STALE_SECONDS = 7 * 24 * 3600

# Change the version when a country moves to another series, so old values are not reused.
_KEY_PREFIX = "live-rate:v1:"

_memory: dict[str, tuple[float, Decimal]] = {}


@functools.cache
def _client(url: str) -> redis.Redis:
    return redis.Redis.from_url(
        url,
        socket_connect_timeout=1,
        socket_timeout=1,
        retry=Retry(NoBackoff(), 0),
    )


def _shared_store() -> redis.Redis | None:
    url = _storage_uri()
    if url is None or not url.startswith(("redis://", "rediss://")):
        return None
    return _client(url)


def _read_shared(country: str) -> tuple[float, Decimal] | None:
    try:
        store = _shared_store()
        raw = store.get(_KEY_PREFIX + country) if store is not None else None
        if raw is None:
            return None
        data = json.loads(raw)
        fetched_at = float(data["fetched_at"])
        rate = Decimal(data["rate"])
    except (redis.RedisError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
        # Type only: a connection error's message can contain the host.
        logger.warning("live-rate cache read failed: %s", type(exc).__name__)
        return None
    if (
        not math.isfinite(fetched_at)
        or not rate.is_finite()
        or not (Decimal(0) < rate < Decimal(1))
    ):
        return None
    return (fetched_at, rate)


def lookup_rate(country: str) -> tuple[Decimal | None, Decimal | None]:
    """Return ``(fresh, stale)`` cached rates for *country* using at most one Redis read.

    *fresh* is set when a cached rate is at most ``FRESH_SECONDS`` old;
    *stale* is set when a cached rate is at most ``STALE_SECONDS`` old.
    """
    now = time.time()
    fresh_cutoff = now - FRESH_SECONDS
    stale_cutoff = now - STALE_SECONDS
    entry = _memory.get(country)
    if entry is not None and entry[0] >= fresh_cutoff:
        return entry[1], entry[1]
    shared = _read_shared(country)
    if shared is not None and (entry is None or shared[0] > entry[0]):
        entry = shared
        _memory[country] = entry
    if entry is None or entry[0] < stale_cutoff:
        return None, None
    fresh = entry[1] if entry[0] >= fresh_cutoff else None
    return fresh, entry[1]


def store_rate(country: str, rate: Decimal) -> None:
    fetched_at = time.time()
    _memory[country] = (fetched_at, rate)
    try:
        store = _shared_store()
        if store is not None:
            value = json.dumps({"fetched_at": fetched_at, "rate": str(rate)})
            store.set(_KEY_PREFIX + country, value, ex=STALE_SECONDS)
    except (redis.RedisError, ValueError) as exc:
        logger.warning("live-rate cache write failed: %s", type(exc).__name__)


def live_rate(country: str, *, allow_stale: bool = True) -> Decimal:
    """Return the cached rate if it is fresh, else fetch it.

    If the source fails, return the last rate known when *allow_stale*, else raise FetchError.
    """
    rate, stale = lookup_rate(country)
    if rate is not None:
        return rate
    fetch_rate.cache_clear()
    try:
        rate = fetch_rate(country)
    except FetchError:
        if allow_stale and stale is not None:
            return stale
        raise
    store_rate(country, rate)
    return rate


def clear_memory() -> None:
    """Forget this process's entries (used in tests)."""
    _memory.clear()
