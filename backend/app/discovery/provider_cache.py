"""Short lived process cache and exponential cooldown for throttled providers."""
from __future__ import annotations

import time
from typing import Any

TTL_SECONDS = 180
MAX_BACKOFF_SECONDS = 300
_cache: dict[str, dict[str, tuple[float, dict[str, Any]]]] = {}
_failures: dict[str, int] = {}
_retry_at: dict[str, float] = {}


def cached_tokens(name: str) -> list[dict[str, Any]]:
    now = time.time()
    entries = _cache.get(name) or {}
    if not entries:
        try:
            from app.intelligence.store import load_provider_discovery

            for item in load_provider_discovery(name):
                address = str(item.get("address") or item.get("mint") or "")
                if not address:
                    continue
                age = max(0, int(item.pop("_provider_cache_age_seconds", 0)))
                item.pop("_provider_cached", None)
                entries[address] = (now - age, item)
            if entries:
                _cache[name] = entries
        except Exception:
            pass
    result: list[dict[str, Any]] = []
    for address, (seen_at, token) in list(entries.items()):
        age = max(0, int(now - seen_at))
        if age > TTL_SECONDS:
            entries.pop(address, None)
            continue
        item = dict(token)
        item["_provider_cached"] = True
        item["_provider_cache_age_seconds"] = age
        result.append(item)
    return result


def should_skip(name: str) -> bool:
    return time.time() < _retry_at.get(name, 0)


def remember_tokens(name: str, tokens: list[dict[str, Any]], *, merge: bool = False) -> None:
    """Store fresh provider rows; partial scans may add rows without refreshing old rows."""
    if not tokens:
        return
    now = time.time()
    old = _cache.get(name, {}) if merge else {}
    if merge and not old:
        # Recover a last-good feed after a process restart from the same
        # SQLite store used for snapshots and the paper journal.
        cached_tokens(name)
        old = _cache.get(name, {})
    entries = {
        address: entry for address, entry in old.items()
        if now - entry[0] <= TTL_SECONDS
    }
    for token in tokens:
        address = str(token.get("address") or token.get("mint") or "")
        if address:
            clean = dict(token)
            clean.pop("_provider_cached", None)
            clean.pop("_provider_cache_age_seconds", None)
            entries[address] = (now, clean)
    if entries:
        _cache[name] = entries
    try:
        from app.intelligence.store import save_provider_discovery

        save_provider_discovery(name, tokens, merge=merge)
    except Exception:
        pass
    _failures[name] = 0
    _retry_at[name] = 0


def merge_cached_tokens(name: str, fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cache fresh rows and combine them with still-valid last-good rows."""
    remember_tokens(name, fresh, merge=True)
    by_address: dict[str, dict[str, Any]] = {}
    for token in cached_tokens(name):
        address = str(token.get("address") or token.get("mint") or "")
        if address:
            by_address[address] = token
    for token in fresh:
        address = str(token.get("address") or token.get("mint") or "")
        if address:
            item = dict(token)
            item.pop("_provider_cached", None)
            item.pop("_provider_cache_age_seconds", None)
            by_address[address] = item
    return list(by_address.values())


def note_failure(name: str) -> list[dict[str, Any]]:
    failures = _failures.get(name, 0) + 1
    _failures[name] = failures
    _retry_at[name] = time.time() + min(MAX_BACKOFF_SECONDS, 5 * (2 ** min(failures - 1, 6)))
    return cached_tokens(name)
