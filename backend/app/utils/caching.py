"""In-memory TTL cache for external weather API responses."""

import asyncio
import hashlib
import json
import time
from typing import Any


class TTLCache:
    """Simple async-safe in-memory key-value cache with per-entry TTL expiration."""

    def __init__(self, ttl_seconds: int = 600, max_size: int = 512) -> None:
        """Initialize cache with a default TTL in seconds and maximum entry count."""
        self._ttl_seconds = max(0, ttl_seconds)
        self._max_size = max_size
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any | None:
        """Return cached value if present and unexpired, otherwise None."""
        if self._ttl_seconds <= 0:
            return None
        async with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if time.monotonic() >= expires_at:
                self._store.pop(key, None)
                return None
            return value

    async def set(self, key: str, value: Any) -> None:
        """Store a value under key with the configured TTL."""
        if self._ttl_seconds <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            if len(self._store) >= self._max_size:
                # Evict expired entries first, then oldest if still full.
                expired = [k for k, (exp, _) in self._store.items() if now >= exp]
                for k in expired:
                    self._store.pop(k, None)
                if len(self._store) >= self._max_size:
                    oldest_key = next(iter(self._store))
                    self._store.pop(oldest_key, None)
            self._store[key] = (now + self._ttl_seconds, value)

    async def clear(self) -> None:
        """Remove all cached entries."""
        async with self._lock:
            self._store.clear()


def make_cache_key(url: str, params: dict[str, Any]) -> str:
    """Build a deterministic cache key from a URL and query parameters."""
    serialized = json.dumps({"url": url, "params": params}, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
