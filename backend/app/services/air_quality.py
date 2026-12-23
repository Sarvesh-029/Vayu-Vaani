"""Air quality service backed by Open-Meteo Air Quality API."""

from typing import Any

from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"


def describe_us_aqi(aqi: float | int | None) -> str:
    """Map US AQI numeric value to a plain-text health category."""
    if aqi is None:
        return "Unknown"
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for sensitive groups"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very unhealthy"
    return "Hazardous"


async def get_air_quality(
    client: OpenMeteoClient,
    *,
    lat: float,
    lon: float,
) -> dict[str, Any]:
    """Fetch current air quality (US AQI, European AQI, PM2.5, PM10) for coordinates."""
    params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "current": "us_aqi,european_aqi,pm2_5,pm10",
        "timezone": "auto",
    }

    payload = await client.get_json(AIR_QUALITY_API_URL, params=params)
    current = payload.get("current") or {}
    us_aqi = current.get("us_aqi")

    return {
        "latitude": payload.get("latitude", lat),
        "longitude": payload.get("longitude", lon),
        "timezone": payload.get("timezone") or "UTC",
        "current": {
            "time": current.get("time"),
            "us_aqi": us_aqi,
            "aqi_category": describe_us_aqi(us_aqi),
            "european_aqi": current.get("european_aqi"),
            "pm2_5_ugm3": current.get("pm2_5"),
            "pm10_ugm3": current.get("pm10"),
        },
        "source": "Open-Meteo Air Quality",
        "fetched_at": format_ist_timestamp(),
    }
