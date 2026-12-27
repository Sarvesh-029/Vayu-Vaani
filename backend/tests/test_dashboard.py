"""Tests for /api/dashboard and /api/current endpoints with Open-Meteo mocked."""

import httpx
import respx
from fastapi.testclient import TestClient

from app.api.chat import get_openmeteo_client
from app.config import Settings, get_settings
from app.main import create_app
from app.services.air_quality import AIR_QUALITY_API_URL
from app.services.forecast import FORECAST_API_URL
from app.services.openmeteo_client import OpenMeteoClient


def _make_test_client() -> TestClient:
    settings = Settings(groq_api_key="", app_env="test")
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_openmeteo_client] = lambda: OpenMeteoClient(
        cache_ttl_seconds=0,
        max_retries=0,
    )
    return TestClient(app)


def _mock_forecast_handler(request: httpx.Request) -> httpx.Response:
    params = request.url.params
    if "current" in params:
        return httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-26T21:00",
                    "temperature_2m": 24.5,
                    "apparent_temperature": 25.1,
                    "relative_humidity_2m": 62,
                    "precipitation": 0.0,
                    "rain": 0.0,
                    "wind_speed_10m": 11.2,
                    "uv_index": 0.0,
                    "weather_code": 1,
                },
            },
        )
    if "hourly" in params:
        times = [f"2026-12-26T{h:02d}:00" for h in range(24)] + [
            f"2026-12-27T{h:02d}:00" for h in range(24)
        ]
        n = len(times)
        return httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "hourly": {
                    "time": times,
                    "temperature_2m": [20.0 + (i % 10) for i in range(n)],
                    "precipitation_probability": [10] * n,
                    "precipitation": [0.0] * n,
                    "wind_speed_10m": [10.0] * n,
                    "uv_index": [2.0] * n,
                    "weather_code": [1] * n,
                },
            },
        )
    days = [f"2026-12-{26 + i:02d}" for i in range(6)] + ["2027-01-01"]
    return httpx.Response(
        200,
        json={
            "latitude": 18.52,
            "longitude": 73.85,
            "timezone": "Asia/Kolkata",
            "daily": {
                "time": days,
                "weather_code": [1] * 7,
                "temperature_2m_max": [30.0] * 7,
                "temperature_2m_min": [16.0] * 7,
                "precipitation_sum": [0.0] * 7,
                "precipitation_probability_max": [15] * 7,
                "wind_speed_10m_max": [14.0] * 7,
                "uv_index_max": [6.5] * 7,
            },
        },
    )


@respx.mock
def test_dashboard_returns_concurrent_weather_and_air() -> None:
    """GET /api/dashboard returns current, 48h hourly, 7d daily, and air quality."""
    respx.get(FORECAST_API_URL).mock(side_effect=_mock_forecast_handler)
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-26T21:00",
                    "us_aqi": 78,
                    "european_aqi": 45,
                    "pm2_5": 24.3,
                    "pm10": 41.0,
                },
            },
        )
    )

    client = _make_test_client()
    response = client.get("/api/dashboard", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 200
    data = response.json()
    assert data["current"]["temperature_c"] == 24.5
    assert len(data["hourly"]) == 48
    assert len(data["daily"]) == 7
    assert data["air"]["us_aqi"] == 78
    assert data["air"]["pm2_5_ugm3"] == 24.3
    assert data["air"]["aqi_category"] == "Moderate"


@respx.mock
def test_dashboard_returns_air_null_when_air_quality_fails() -> None:
    """GET /api/dashboard returns air=null if only Open-Meteo Air Quality fails."""
    respx.get(FORECAST_API_URL).mock(side_effect=_mock_forecast_handler)
    respx.get(AIR_QUALITY_API_URL).mock(return_value=httpx.Response(503))

    client = _make_test_client()
    response = client.get("/api/dashboard", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 200
    data = response.json()
    assert data["current"]["temperature_c"] == 24.5
    assert len(data["daily"]) == 7
    assert data["air"] is None


@respx.mock
def test_dashboard_returns_502_when_forecast_fails() -> None:
    """GET /api/dashboard returns 502 if forecast fails."""
    respx.get(FORECAST_API_URL).mock(return_value=httpx.Response(502))
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={"current": {"us_aqi": 50, "pm2_5": 12.0, "pm10": 20.0}},
        )
    )

    client = _make_test_client()
    response = client.get("/api/dashboard", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 502


@respx.mock
def test_current_returns_point_weather() -> None:
    """GET /api/current returns current conditions for a map point."""
    respx.get(FORECAST_API_URL).mock(side_effect=_mock_forecast_handler)

    client = _make_test_client()
    response = client.get("/api/current", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 200
    data = response.json()
    assert data["current"]["temperature_c"] == 24.5
    assert data["current"]["weather_description"] == "Mainly clear"


@respx.mock
def test_current_returns_502_when_forecast_fails() -> None:
    """GET /api/current returns 502 when Open-Meteo forecast fails."""
    respx.get(FORECAST_API_URL).mock(return_value=httpx.Response(500))

    client = _make_test_client()
    response = client.get("/api/current", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 502


def test_dashboard_and_current_validate_coordinates() -> None:
    """Out-of-range lat/lon return 422 validation error."""
    client = _make_test_client()

    r1 = client.get("/api/dashboard", params={"lat": 95.0, "lon": 73.85})
    r2 = client.get("/api/dashboard", params={"lat": 18.52, "lon": -190.0})
    r3 = client.get("/api/current", params={"lat": -91.0, "lon": 73.85})

    assert r1.status_code == 422
    assert r2.status_code == 422
    assert r3.status_code == 422


@respx.mock
def test_alerts_endpoint_returns_triggered_alerts() -> None:
    """GET /api/alerts returns derived alerts with disclaimer and triggering values."""
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-27", "2026-12-28"],
                    "weather_code": [65, 1],
                    "temperature_2m_max": [31.0, 41.5],
                    "temperature_2m_min": [24.0, 27.0],
                    "precipitation_sum": [120.0, 0.0],
                    "precipitation_probability_max": [95, 5],
                    "wind_speed_10m_max": [20.0, 15.0],
                    "uv_index_max": [5.0, 8.0],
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
                    "time": "2026-12-27T20:00",
                    "us_aqi": 165,
                    "pm2_5": 80.0,
                    "pm10": 110.0,
                },
            },
        )
    )

    client = _make_test_client()
    response = client.get("/api/alerts", params={"lat": 19.07, "lon": 72.87})

    assert response.status_code == 200
    data = response.json()
    assert "not an official IMD warning" in data["disclaimer"]
    assert data["alert_count"] == 3
    types = {a["type"] for a in data["alerts"]}
    assert types == {"heavy_rain", "heatwave", "poor_aqi"}


@respx.mock
def test_alerts_endpoint_returns_empty_when_no_thresholds_exceeded() -> None:
    """GET /api/alerts returns alert_count=0 and empty list when weather is mild."""
    respx.get(FORECAST_API_URL).mock(side_effect=_mock_forecast_handler)
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "current": {"time": "2026-12-27T20:00", "us_aqi": 55, "pm2_5": 14.0, "pm10": 25.0},
            },
        )
    )

    client = _make_test_client()
    response = client.get("/api/alerts", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 200
    data = response.json()
    assert data["alert_count"] == 0
    assert data["alerts"] == []


@respx.mock
def test_alerts_endpoint_returns_502_on_openmeteo_failure() -> None:
    """GET /api/alerts returns 502 if Open-Meteo fails."""
    respx.get(FORECAST_API_URL).mock(return_value=httpx.Response(503))

    client = _make_test_client()
    response = client.get("/api/alerts", params={"lat": 18.52, "lon": 73.85})

    assert response.status_code == 502
