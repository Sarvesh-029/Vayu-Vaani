"""Geocoding and reverse geocoding services."""

import asyncio
import time
from typing import Any

import httpx

from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError
from app.utils.caching import TTLCache, make_cache_key
from app.utils.time_helpers import format_ist_timestamp, get_location_date_context

GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_USER_AGENT = "Vayu-Vaani/0.1.0 (Weather Assistant; https://github.com/vayu-vaani)"
NOMINATIM_MIN_INTERVAL_SECONDS = 1.0

_reverse_cache = TTLCache(ttl_seconds=3600, max_size=512)
_nominatim_lock = asyncio.Lock()
_last_nominatim_request_ts: float = 0.0


def _format_candidate(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw Open-Meteo geocoding result into a concise candidate dict."""
    return {
        "name": raw.get("name"),
        "lat": raw.get("latitude"),
        "lon": raw.get("longitude"),
        "state": raw.get("admin1"),
        "country": raw.get("country"),
        "country_code": raw.get("country_code"),
        "timezone": raw.get("timezone") or "UTC",
        "population": raw.get("population") or 0,
    }


def _is_ambiguous(candidates: list[dict[str, Any]]) -> bool:
    """Return True when multiple distinct candidates could plausibly match the query."""
    if len(candidates) <= 1:
        return False

    top = candidates[0]
    second = candidates[1]
    top_pop = top.get("population") or 0
    second_pop = second.get("population") or 0

    # If the top result is in India and the second is outside India with < 25% of top population,
    # prefer the Indian match without forcing unnecessary clarification.
    if (
        top.get("country_code") == "IN"
        and second.get("country_code") != "IN"
        and top_pop > 0
        and second_pop < 0.25 * top_pop
    ):
        return False

    # Ambiguous if second candidate has substantial population relative to the first,
    # or if population metadata is missing for both.
    if top_pop == 0 and second_pop == 0:
        return True
    return bool(top_pop > 0 and second_pop >= 0.20 * top_pop)


async def geocode_location(client: OpenMeteoClient, query: str) -> dict[str, Any]:
    """Resolve a place name to coordinates, region metadata, and ambiguity status."""
    cleaned = query.strip()
    if not cleaned:
        return {
            "found": False,
            "ambiguous": False,
            "query": query,
            "candidates": [],
            "message": "Location query cannot be empty.",
        }

    payload = await client.get_json(
        GEOCODING_API_URL,
        params={"name": cleaned, "count": 5, "language": "en", "format": "json"},
    )
    raw_results = payload.get("results") or []
    candidates = [_format_candidate(item) for item in raw_results]

    if not candidates:
        return {
            "found": False,
            "ambiguous": False,
            "query": cleaned,
            "candidates": [],
            "source": "Open-Meteo Geocoding",
            "fetched_at": format_ist_timestamp(),
        }

    ambiguous = _is_ambiguous(candidates)
    top = candidates[0]
    return {
        "found": True,
        "ambiguous": ambiguous,
        "query": cleaned,
        "location": None if ambiguous else top,
        "candidates": candidates,
        "date_context": get_location_date_context(top["timezone"]),
        "source": "Open-Meteo Geocoding",
        "fetched_at": format_ist_timestamp(),
    }


def _extract_place_name(payload: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    """Extract (place_name, state, country) from a Nominatim reverse-geocode payload."""
    address = payload.get("address") or {}
    city_like = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("suburb")
        or address.get("municipality")
        or address.get("county")
        or payload.get("name")
    )
    state = address.get("state")
    country = address.get("country")
    if not city_like and payload.get("display_name"):
        city_like = str(payload["display_name"]).split(",")[0].strip() or None
    return city_like, state, country


async def reverse_geocode_coordinates(
    lat: float,
    lon: float,
    *,
    http_client: httpx.AsyncClient | None = None,
    use_cache: bool = True,
    min_interval_seconds: float = NOMINATIM_MIN_INTERVAL_SECONDS,
) -> dict[str, Any]:
    """Reverse geocode (lat, lon) via Nominatim with caching, User-Agent, and 1 req/s limit.

    Coordinates are never written to logs or persisted on disk.
    """
    rounded_lat = round(lat, 3)
    rounded_lon = round(lon, 3)
    cache_key = make_cache_key(NOMINATIM_REVERSE_URL, {"lat": rounded_lat, "lon": rounded_lon})
    if use_cache:
        cached = await _reverse_cache.get(cache_key)
        if cached is not None:
            return cached

    params = {
        "lat": lat,
        "lon": lon,
        "format": "jsonv2",
        "zoom": 12,
        "addressdetails": 1,
    }
    headers = {
        "User-Agent": NOMINATIM_USER_AGENT,
        "Accept": "application/json",
    }

    global _last_nominatim_request_ts
    async with _nominatim_lock:
        if min_interval_seconds > 0 and _last_nominatim_request_ts > 0:
            elapsed = time.monotonic() - _last_nominatim_request_ts
            if elapsed < min_interval_seconds:
                await asyncio.sleep(min_interval_seconds - elapsed)
        try:
            if http_client is not None:
                response = await http_client.get(
                    NOMINATIM_REVERSE_URL, params=params, headers=headers, timeout=10.0
                )
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.get(
                        NOMINATIM_REVERSE_URL,
                        params=params,
                        headers=headers,
                    )
        except httpx.TimeoutException as exc:
            raise OpenMeteoError("Reverse geocoding request timed out.", retryable=True) from exc
        except httpx.RequestError as exc:
            raise OpenMeteoError(
                f"Network error during reverse geocoding: {type(exc).__name__}",
                retryable=True,
            ) from exc
        finally:
            _last_nominatim_request_ts = time.monotonic()

    if response.status_code == 429 or response.status_code >= 500:
        raise OpenMeteoError(
            f"Reverse geocoding service returned HTTP {response.status_code}.",
            retryable=True,
        )
    if response.status_code >= 400:
        raise OpenMeteoError(
            f"Reverse geocoding request rejected with HTTP {response.status_code}.",
            retryable=False,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise OpenMeteoError("Reverse geocoding returned invalid JSON.", retryable=False) from exc

    if not isinstance(payload, dict) or payload.get("error"):
        raise OpenMeteoError("Reverse geocoding could not resolve coordinates.", retryable=False)

    name, state, country = _extract_place_name(payload)
    if not name:
        raise OpenMeteoError("Reverse geocoding returned no place name.", retryable=False)

    result = {
        "found": True,
        "name": name,
        "state": state,
        "country": country,
        "display_name": payload.get("display_name") or name,
        "source": "Nominatim",
        "fetched_at": format_ist_timestamp(),
    }
    if use_cache:
        await _reverse_cache.set(cache_key, result)
    return result
