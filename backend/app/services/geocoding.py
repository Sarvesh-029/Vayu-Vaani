"""Geocoding service backed by Open-Meteo Geocoding API."""

from typing import Any

from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp, get_location_date_context

GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"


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
