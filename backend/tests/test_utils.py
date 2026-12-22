"""Tests for utility modules: weather codes, TTL cache, and timezone helpers."""

from datetime import UTC, datetime

from app.utils.caching import TTLCache, make_cache_key
from app.utils.time_helpers import format_ist_timestamp, get_location_date_context
from app.utils.weather_codes import describe_weather_code


def test_describe_weather_code_known_and_unknown() -> None:
    """Known WMO codes return readable descriptions; unknown codes fall back cleanly."""
    assert describe_weather_code(0) == "Clear sky"
    assert describe_weather_code(65) == "Heavy rain"
    assert describe_weather_code(None) == "Unknown conditions"
    assert describe_weather_code(999) == "Weather code 999"


async def test_ttl_cache_hit_and_expiry() -> None:
    """TTLCache returns stored values before expiration and evicts after."""
    cache = TTLCache(ttl_seconds=60)
    key = make_cache_key("https://example.com", {"q": "pune"})
    await cache.set(key, {"temp": 28})
    assert await cache.get(key) == {"temp": 28}

    zero_cache = TTLCache(ttl_seconds=0)
    await zero_cache.set(key, {"temp": 28})
    assert await zero_cache.get(key) is None


def test_time_helpers_ist_and_location_timezone() -> None:
    """Timestamps format in IST and location dates resolve in the target timezone."""
    utc_dt = datetime(2026, 12, 22, 18, 45, tzinfo=UTC)
    assert format_ist_timestamp(utc_dt) == "23 Dec 2026 00:15 IST"

    # At 18:45 UTC on Dec 22, Asia/Kolkata is already Dec 23 00:15, while UTC is still Dec 22.
    ist_ctx = get_location_date_context("Asia/Kolkata", now_utc=utc_dt)
    utc_ctx = get_location_date_context("UTC", now_utc=utc_dt)
    assert ist_ctx["today"] == "2026-12-23"
    assert ist_ctx["tomorrow"] == "2026-12-24"
    assert utc_ctx["today"] == "2026-12-22"
    assert utc_ctx["tomorrow"] == "2026-12-23"
