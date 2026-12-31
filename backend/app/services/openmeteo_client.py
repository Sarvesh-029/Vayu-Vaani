"""Resilient async HTTP client for Open-Meteo endpoints with TTL caching and retries."""

import asyncio
import logging
from typing import Any

import httpx

from app.utils.caching import TTLCache, make_cache_key

logger = logging.getLogger("vayu_vaani.openmeteo")


class OpenMeteoError(Exception):
    """Structured error raised when an Open-Meteo request fails."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class OpenMeteoClient:
    """Async HTTP client with in-memory TTL caching, timeouts, and bounded retries."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        cache_ttl_seconds: int = 600,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._cache = TTLCache(ttl_seconds=cache_ttl_seconds)
        self._external_client = http_client

    async def get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        """Fetch a JSON object from url with params, using cache and bounded retries."""
        payload = await self._get_json_raw(url, params)
        if not isinstance(payload, dict):
            raise OpenMeteoError("Unexpected non-object JSON payload.", retryable=False)
        return payload

    async def get_json_batch(self, url: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Fetch a batched JSON list (or single object) from url with params."""
        payload = await self._get_json_raw(url, params)
        if isinstance(payload, dict):
            return [payload]
        if isinstance(payload, list) and all(isinstance(item, dict) for item in payload):
            return payload
        raise OpenMeteoError("Unexpected non-list JSON payload.", retryable=False)

    async def _get_json_raw(self, url: str, params: dict[str, Any]) -> Any:
        """Fetch JSON from url with params, using cache and bounded retries on transient errors."""
        cache_key = make_cache_key(url, params)
        cached = await self._cache.get(cache_key)
        if cached is not None:
            logger.debug("Cache hit for %s", url)
            return cached

        last_error: OpenMeteoError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                data = await self._request_once(url, params)
                await self._cache.set(cache_key, data)
                return data
            except OpenMeteoError as exc:
                last_error = exc
                if not exc.retryable or attempt >= self._max_retries:
                    raise
                backoff = 0.25 * (2**attempt)
                logger.warning(
                    "Retrying %s (attempt %d/%d) after transient error: %s",
                    url,
                    attempt + 1,
                    self._max_retries,
                    exc.message,
                )
                await asyncio.sleep(backoff)

        assert last_error is not None
        raise last_error

    async def _request_once(self, url: str, params: dict[str, Any]) -> Any:
        """Execute a single HTTP GET request and parse the JSON response."""
        try:
            if self._external_client is not None:
                response = await self._external_client.get(
                    url, params=params, timeout=self._timeout_seconds
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            raise OpenMeteoError(
                f"Request to {url} timed out after {self._timeout_seconds}s.",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise OpenMeteoError(
                f"Network error contacting {url}: {type(exc).__name__}",
                retryable=True,
            ) from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise OpenMeteoError(
                f"Upstream service returned HTTP {response.status_code}.",
                retryable=True,
            )
        if response.status_code >= 400:
            raise OpenMeteoError(
                f"Upstream request rejected with HTTP {response.status_code}.",
                retryable=False,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise OpenMeteoError("Upstream returned invalid JSON.", retryable=False) from exc

        if not isinstance(payload, (dict, list)):
            raise OpenMeteoError("Unexpected JSON payload type.", retryable=False)
        return payload
