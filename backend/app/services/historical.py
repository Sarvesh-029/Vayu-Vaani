"""Historical weather statistics service backed by Open-Meteo Archive API."""

from statistics import mean
from typing import Any

from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"


def _numeric_values(values: list[Any] | None) -> list[float]:
    """Filter out None values and convert numbers to float."""
    return [float(v) for v in (values or []) if v is not None]


async def get_historical_weather(
    client: OpenMeteoClient,
    *,
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Fetch historical daily weather and compute aggregated summary statistics."""
    params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "daily": "temperature_2m_max,temperature_2m_min,temperature_2m_mean,precipitation_sum",
        "timezone": "auto",
    }

    payload = await client.get_json(ARCHIVE_API_URL, params=params)
    daily = payload.get("daily") or {}
    dates = daily.get("time") or []

    means = _numeric_values(daily.get("temperature_2m_mean"))
    maxes = _numeric_values(daily.get("temperature_2m_max"))
    mins = _numeric_values(daily.get("temperature_2m_min"))
    precip = _numeric_values(daily.get("precipitation_sum"))

    stats = {
        "days_with_data": len(dates),
        "mean_temp_c": round(mean(means), 1) if means else None,
        "max_temp_c": round(max(maxes), 1) if maxes else None,
        "min_temp_c": round(min(mins), 1) if mins else None,
        "total_rainfall_mm": round(sum(precip), 1) if precip else None,
        "rainy_days_count": sum(1 for p in precip if p >= 1.0) if precip else 0,
    }

    return {
        "latitude": payload.get("latitude", lat),
        "longitude": payload.get("longitude", lon),
        "timezone": payload.get("timezone") or "UTC",
        "start_date": start_date,
        "end_date": end_date,
        "stats": stats,
        "source": "Open-Meteo Archive",
        "fetched_at": format_ist_timestamp(),
    }
