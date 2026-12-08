"""Short lived process cache and exponential cooldown for throttled providers."""
from __future__ import annotations

import time
from typing import Any

TTL_SECONDS = 180
MAX_BACKOFF_SECONDS = 300
_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_failures: dict[str, int] = {}
_retry_at: dict[str, float] = {}


def cached_tokens(name: str) -> list[dict[str, Any]]:
    entry = _cache.get(name)
    if entry and time.time() - entry[0] <= TTL_SECONDS:
        return [dict(item) for item in entry[1]]
    return []


def should_skip(name: str) -> bool:
    return time.time() < _retry_at.get(name, 0)


def remember_tokens(name: str, tokens: list[dict[str, Any]]) -> None:
    if tokens:
        _cache[name] = (time.time(), [dict(item) for item in tokens])
        _failures[name] = 0
        _retry_at[name] = 0


def note_failure(name: str) -> list[dict[str, Any]]:
    failures = _failures.get(name, 0) + 1
    _failures[name] = failures
    _retry_at[name] = time.time() + min(MAX_BACKOFF_SECONDS, 5 * (2 ** min(failures - 1, 6)))
    return cached_tokens(name)
