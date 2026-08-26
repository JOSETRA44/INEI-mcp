"""Pluggable cache backends.

The MCP server is a long-lived process, so an in-memory dict is ideal there.
The CLI runs as a fresh short-lived process every invocation, so it needs a
disk-backed cache to make repeated research queries instant across runs.

All backends implement the same ``CacheBackend`` Protocol, so ``INEIClient``
neither knows nor cares which one it was handed.

Entries on disk carry both a machine field (``expires``, a float epoch used for
eviction) and the human/spec fields (``fetched_at`` / ``expires_at`` ISO-8601,
``status``) so a cache directory can be inspected without this code.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from platformdirs import user_cache_dir

APP_NAME = "inei-mcp"


def _iso(ts: float) -> str:
    """Epoch seconds -> ``2026-08-20T14:03:11Z``."""
    return (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def make_key(base_url: str, method: str, path: str, params: dict | None = None) -> str:
    """Build a cache key from request identity only.

    The key material is ``(base_url, method, path, sorted query params)`` — never
    headers, never credentials. The INEI Estadist API needs no API key, but the
    rule holds anyway so a secret can never leak into a filename or a cache file.
    """
    items = sorted((str(k), str(v)) for k, v in (params or {}).items())
    material = "|".join(
        [base_url.rstrip("/"), method.upper(), path, "&".join(f"{k}={v}" for k, v in items)]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def default_cache_dir() -> Path:
    """Per-user cache directory, e.g. ``%LOCALAPPDATA%\\inei-mcp\\Cache``.

    ``INEI_CACHE_DIR`` overrides it — handy for tests, CI, and throwaway runs.
    """
    override = os.environ.get("INEI_CACHE_DIR")
    return Path(override) if override else Path(user_cache_dir(APP_NAME))


@runtime_checkable
class CacheBackend(Protocol):
    """Minimal contract every cache backend must satisfy."""

    def get(self, key: str) -> Any | None:
        """Return the cached value for ``key``, or ``None`` if missing/expired."""
        ...

    def set(self, key: str, value: Any, ttl: int) -> None:
        """Store ``value`` under ``key`` for ``ttl`` seconds (no-op if ttl <= 0)."""
        ...

    @property
    def location(self) -> str:
        """Human-readable location, shown by ``inei cache path``."""
        ...

    def stats(self) -> dict:
        """Entry counts and size, shown by ``inei cache stats``."""
        ...

    def clear(self) -> int:
        """Drop every entry; returns how many were removed."""
        ...


class MemoryCache:
    """In-process cache. Fast, ephemeral — used by the long-lived MCP server."""

    def __init__(self) -> None:
        self._store: dict[str, dict] = {}

    def get(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry and time.time() < entry["expires"]:
            return entry["data"]
        return None

    def set(self, key: str, value: Any, ttl: int) -> None:
        if ttl > 0:
            self._store[key] = {"data": value, "expires": time.time() + ttl}

    # -- introspection (the `cache` subcommand talks to this) ---------------

    @property
    def location(self) -> str:
        return "<memory>"

    def stats(self) -> dict:
        now = time.time()
        live = [e for e in self._store.values() if e["expires"] > now]
        return {
            "backend": "memory",
            "location": self.location,
            "entries": len(live),
            "expired": len(self._store) - len(live),
            "bytes": 0,
        }

    def clear(self) -> int:
        n = len(self._store)
        self._store.clear()
        return n


class NullCache:
    """Reads nothing, writes nothing — what ``--no-cache`` installs."""

    def get(self, key: str) -> Any | None:
        return None

    def set(self, key: str, value: Any, ttl: int) -> None:
        return None

    @property
    def location(self) -> str:
        return "<disabled>"

    def stats(self) -> dict:
        return {
            "backend": "none",
            "location": self.location,
            "entries": 0,
            "expired": 0,
            "bytes": 0,
        }

    def clear(self) -> int:
        return 0


class DiskCache:
    """Filesystem cache. Persists between processes — used by the CLI.

    Each entry is a small JSON file named by the SHA-256 of its key, holding the
    value plus an absolute expiry timestamp. Only JSON-serializable values are
    supported (every INEI response is JSON, so this is fine).
    """

    def __init__(self, cache_dir: str | Path) -> None:
        self._dir = Path(cache_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self._dir / f"{digest}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        if time.time() >= entry.get("expires", 0):
            # Expired — clean it up opportunistically.
            path.unlink(missing_ok=True)
            return None
        return entry.get("data")

    def set(self, key: str, value: Any, ttl: int) -> None:
        if ttl <= 0:
            return
        now = time.time()
        entry = {
            "data": value,
            "expires": now + ttl,
            "fetched_at": _iso(now),
            "expires_at": _iso(now + ttl),
            "status": 200,  # only 2xx responses ever reach the cache
        }
        try:
            self._path(key).write_text(
                json.dumps(entry, ensure_ascii=False), encoding="utf-8"
            )
        except (OSError, TypeError):
            # Caching is best-effort; never let a cache write break a query.
            pass

    # -- introspection (the `cache` subcommand talks to this) ---------------

    @property
    def location(self) -> str:
        return str(self._dir)

    def stats(self) -> dict:
        """Count live vs expired entries and total bytes on disk."""
        live = expired = 0
        total = 0
        now = time.time()
        for path in self._dir.glob("*.json"):
            try:
                total += path.stat().st_size
                entry = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if entry.get("expires", 0) > now:
                live += 1
            else:
                expired += 1
        return {
            "backend": "disk",
            "location": self.location,
            "entries": live,
            "expired": expired,
            "bytes": total,
        }

    def clear(self) -> int:
        """Delete every entry; returns how many files were removed."""
        removed = 0
        for path in self._dir.glob("*.json"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return removed


def build_cache(backend: str, cache_dir: str | Path | None = None) -> CacheBackend:
    """Factory: return the cache backend named by ``backend``."""
    if backend == "disk":
        return DiskCache(cache_dir or default_cache_dir())
    if backend == "none":
        return NullCache()
    return MemoryCache()
