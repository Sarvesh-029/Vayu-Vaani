"""Tests for OpenMeteoClient, geocoding, and forecast services using respx."""

import httpx
import pytest
import respx

from app.services.forecast import FORECAST_API_URL, get_forecast
from app.services.geocoding import GEOCODING_API_URL, geocode_location
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError


@respx.mock
async def test_openmeteo_client_caches_responses() -> None:
    """Identical requests within TTL hit the in-memory cache instead of HTTP."""
    route = respx.get("https://api.example.com/data").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    client = OpenMeteoClient(cache_ttl_seconds=600)

    first = await client.get_json("https://api.example.com/data", {"a": 1})
    second = await client.get_json("https://api.example.com/data", {"a": 1})

    assert first == {"ok": True}
    assert second == {"ok": True}
    assert route.call_count == 1


@respx.mock
async def test_openmeteo_client_retries_on_5xx_then_succeeds() -> None:
    """Transient 503 responses are retried up to max_retries."""
    route = respx.get("https://api.example.com/retry").mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(200, json={"recovered": True}),
        ]
    )
    client = OpenMeteoClient(max_retries=2, cache_ttl_seconds=0)

    result = await client.get_json("https://api.example.com/retry", {})
    assert result == {"recovered": True}
    assert route.call_count == 2


@respx.mock
async def test_openmeteo_client_non_retryable_4xx() -> None:
    """4xx errors fail immediately with retryable=False."""
    route = respx.get("https://api.example.com/bad").mock(return_value=httpx.Response(400))
    client = OpenMeteoClient(max_retries=2, cache_ttl_seconds=0)

    with pytest.raises(OpenMeteoError) as exc_info:
        await client.get_json("https://api.example.com/bad", {})

    assert exc_info.value.retryable is False
    assert route.call_count == 1


@respx.mock
async def test_geocode_location_unambiguous_pune() -> None:
    """Single dominant Indian city returns found=True, ambiguous=False."""
    respx.get(GEOCODING_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Pune",
                        "latitude": 18.51957,
                        "longitude": 73.85535,
                        "admin1": "Maharashtra",
                        "country": "India",
                        "country_code": "IN",
                        "timezone": "Asia/Kolkata",
                        "population": 3124458,
                    }
                ]
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await geocode_location(client, "Pune")

    assert result["found"] is True
    assert result["ambiguous"] is False
    assert result["location"]["name"] == "Pune"
    assert result["location"]["state"] == "Maharashtra"
    assert result["date_context"]["timezone"] == "Asia/Kolkata"


@respx.mock
async def test_geocode_location_ambiguous_candidates() -> None:
    """Multiple similarly sized candidates return ambiguous=True with options."""
    respx.get(GEOCODING_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Aurangabad",
                        "latitude": 19.8762,
                        "longitude": 75.3433,
                        "admin1": "Maharashtra",
                        "country": "India",
                        "country_code": "IN",
                        "timezone": "Asia/Kolkata",
                        "population": 1175116,
                    },
                    {
                        "name": "Aurangabad",
                        "latitude": 24.7521,
                        "longitude": 84.3742,
                        "admin1": "Bihar",
                        "country": "India",
                        "country_code": "IN",
                        "timezone": "Asia/Kolkata",
                        "population": 300000,
                    },
                ]
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await geocode_location(client, "Aurangabad")

    assert result["found"] is True
    assert result["ambiguous"] is True
    assert result["location"] is None
    assert len(result["candidates"]) == 2


@respx.mock
async def test_get_forecast_daily() -> None:
    """Daily forecast formats temperature, rain probability, and weather descriptions."""
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-23", "2026-12-24"],
                    "weather_code": [1, 61],
                    "temperature_2m_max": [29.4, 27.1],
                    "temperature_2m_min": [15.2, 16.0],
                    "precipitation_sum": [0.0, 4.2],
                    "precipitation_probability_max": [10, 75],
                    "wind_speed_10m_max": [12.5, 18.0],
                    "uv_index_max": [6.5, 5.0],
                },
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await get_forecast(client, lat=18.52, lon=73.85, days=2, granularity="daily")

    assert result["source"] == "Open-Meteo"
    assert len(result["daily"]) == 2
    assert result["daily"][1]["weather_description"] == "Slight rain"
    assert result["daily"][1]["rain_probability_max_pct"] == 75
