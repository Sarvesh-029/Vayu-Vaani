"""Tests for Phase 2 services, tool validation, and /api/locations CRUD."""

from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from app.agent.tools import execute_tool
from app.config import Settings, get_settings
from app.main import create_app
from app.services.air_quality import AIR_QUALITY_API_URL, get_air_quality
from app.services.alerts import ADVISORY_DISCLAIMER, get_derived_alerts
from app.services.forecast import FORECAST_API_URL
from app.services.historical import ARCHIVE_API_URL, get_historical_weather
from app.services.openmeteo_client import OpenMeteoClient


@respx.mock
async def test_get_historical_weather_computes_aggregates() -> None:
    """Historical weather service computes mean, max, min, and total rainfall."""
    respx.get(ARCHIVE_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2025-07-01", "2025-07-02"],
                    "temperature_2m_mean": [28.0, 29.0],
                    "temperature_2m_max": [31.0, 32.5],
                    "temperature_2m_min": [25.0, 26.0],
                    "precipitation_sum": [12.4, 0.2],
                },
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await get_historical_weather(
        client, lat=19.07, lon=72.87, start_date="2025-07-01", end_date="2025-07-02"
    )

    assert result["stats"]["days_with_data"] == 2
    assert result["stats"]["mean_temp_c"] == 28.5
    assert result["stats"]["max_temp_c"] == 32.5
    assert result["stats"]["min_temp_c"] == 25.0
    assert result["stats"]["total_rainfall_mm"] == 12.6
    assert result["stats"]["rainy_days_count"] == 1


@respx.mock
async def test_get_air_quality_returns_category() -> None:
    """Air quality service returns US AQI, PM2.5, PM10, and category."""
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-23T12:00",
                    "us_aqi": 165,
                    "european_aqi": 72,
                    "pm2_5": 68.4,
                    "pm10": 110.2,
                },
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await get_air_quality(client, lat=19.07, lon=72.87)

    assert result["current"]["us_aqi"] == 165
    assert result["current"]["aqi_category"] == "Unhealthy"
    assert result["current"]["pm2_5_ugm3"] == 68.4


@respx.mock
async def test_get_derived_alerts_triggers_rules_with_disclaimer() -> None:
    """Derived alerts trigger heavy rain, heatwave, and poor AQI with disclaimer."""
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-24"],
                    "weather_code": [65],
                    "temperature_2m_max": [41.5],
                    "temperature_2m_min": [28.0],
                    "precipitation_sum": [80.0],
                    "precipitation_probability_max": [90],
                    "wind_speed_10m_max": [50.0],
                    "uv_index_max": [8.0],
                },
            },
        )
    )
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-23T12:00",
                    "us_aqi": 180,
                    "pm2_5": 90.0,
                    "pm10": 140.0,
                },
            },
        )
    )
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await get_derived_alerts(client, lat=19.07, lon=72.87, days=1)

    assert result["disclaimer"] == ADVISORY_DISCLAIMER
    alert_types = {a["type"] for a in result["alerts"]}
    assert alert_types == {"heavy_rain", "heatwave", "strong_wind", "poor_aqi"}


async def test_historical_tool_rejects_inverted_dates() -> None:
    """get_historical_weather tool returns validation error when start_date > end_date."""
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await execute_tool(
        "get_historical_weather",
        {"lat": 19.0, "lon": 72.8, "start_date": "2026-07-10", "end_date": "2026-07-01"},
        client,
    )
    assert "error" in result
    assert result["retryable"] is False


def test_locations_crud_endpoints(tmp_path: Path) -> None:
    """POST, GET, duplicate check, and DELETE work on /api/locations."""
    db_url = f"sqlite:///{tmp_path / 'locations_test.db'}"
    settings = Settings(gemini_api_key="test-key", database_url=db_url)
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings

    client = TestClient(app)

    create_resp = client.post(
        "/api/locations",
        json={
            "name": "Pune",
            "lat": 18.52,
            "lon": 73.85,
            "state": "Maharashtra",
            "country": "India",
            "timezone": "Asia/Kolkata",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["name"] == "Pune"

    dup_resp = client.post(
        "/api/locations",
        json={"name": "Pune", "lat": 18.52, "lon": 73.85},
    )
    assert dup_resp.status_code == 409

    list_resp = client.get("/api/locations")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    del_resp = client.delete(f"/api/locations/{created['id']}")
    assert del_resp.status_code == 204

    assert client.get("/api/locations").json() == []
