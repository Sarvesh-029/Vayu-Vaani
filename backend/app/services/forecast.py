"""Weather forecast service backed by Open-Meteo Forecast API."""

from typing import Any, Literal

from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp, get_location_date_context
from app.utils.weather_codes import describe_weather_code

FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"

Granularity = Literal["current", "hourly", "daily"]


def _build_current_block(raw_current: dict[str, Any]) -> dict[str, Any]:
    """Format Open-Meteo current weather payload with weather code text."""
    code = raw_current.get("weather_code")
    return {
        "time": raw_current.get("time"),
        "temperature_c": raw_current.get("temperature_2m"),
        "feels_like_c": raw_current.get("apparent_temperature"),
        "humidity_pct": raw_current.get("relative_humidity_2m"),
        "precipitation_mm": raw_current.get("precipitation"),
        "rain_mm": raw_current.get("rain"),
        "wind_speed_kmh": raw_current.get("wind_speed_10m"),
        "uv_index": raw_current.get("uv_index"),
        "weather_code": code,
        "weather_description": describe_weather_code(code),
    }


def _build_daily_block(raw_daily: dict[str, Any]) -> list[dict[str, Any]]:
    """Format parallel daily arrays into a list of per-day forecast records."""
    dates = raw_daily.get("time") or []
    records: list[dict[str, Any]] = []
    for idx, day in enumerate(dates):
        codes = raw_daily.get("weather_code") or []
        code = codes[idx] if idx < len(codes) else None
        records.append(
            {
                "date": day,
                "temp_max_c": _at(raw_daily, "temperature_2m_max", idx),
                "temp_min_c": _at(raw_daily, "temperature_2m_min", idx),
                "precipitation_sum_mm": _at(raw_daily, "precipitation_sum", idx),
                "rain_probability_max_pct": _at(raw_daily, "precipitation_probability_max", idx),
                "wind_speed_max_kmh": _at(raw_daily, "wind_speed_10m_max", idx),
                "uv_index_max": _at(raw_daily, "uv_index_max", idx),
                "weather_code": code,
                "weather_description": describe_weather_code(code),
            }
        )
    return records


def _build_hourly_block(raw_hourly: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """Format parallel hourly arrays into a bounded list of hourly forecast records."""
    times = (raw_hourly.get("time") or [])[:limit]
    records: list[dict[str, Any]] = []
    for idx, timestamp in enumerate(times):
        codes = raw_hourly.get("weather_code") or []
        code = codes[idx] if idx < len(codes) else None
        records.append(
            {
                "time": timestamp,
                "temperature_c": _at(raw_hourly, "temperature_2m", idx),
                "rain_probability_pct": _at(raw_hourly, "precipitation_probability", idx),
                "precipitation_mm": _at(raw_hourly, "precipitation", idx),
                "wind_speed_kmh": _at(raw_hourly, "wind_speed_10m", idx),
                "uv_index": _at(raw_hourly, "uv_index", idx),
                "weather_code": code,
                "weather_description": describe_weather_code(code),
            }
        )
    return records


def _at(mapping: dict[str, Any], key: str, idx: int) -> Any:
    """Safely index into an Open-Meteo column array."""
    values = mapping.get(key) or []
    return values[idx] if idx < len(values) else None


async def get_forecast(
    client: OpenMeteoClient,
    *,
    lat: float,
    lon: float,
    days: int = 3,
    granularity: Granularity = "daily",
) -> dict[str, Any]:
    """Fetch current, hourly, or daily forecast from Open-Meteo for coordinates."""
    params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "timezone": "auto",
        "forecast_days": days,
    }

    if granularity == "current":
        params["current"] = (
            "temperature_2m,apparent_temperature,relative_humidity_2m,"
            "precipitation,rain,weather_code,wind_speed_10m,uv_index"
        )
    elif granularity == "hourly":
        params["hourly"] = (
            "temperature_2m,precipitation_probability,precipitation,"
            "wind_speed_10m,uv_index,weather_code"
        )
    else:
        params["daily"] = (
            "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_sum,precipitation_probability_max,wind_speed_10m_max,uv_index_max"
        )

    payload = await client.get_json(FORECAST_API_URL, params=params)
    tz_name = payload.get("timezone") or "UTC"

    result: dict[str, Any] = {
        "latitude": payload.get("latitude", lat),
        "longitude": payload.get("longitude", lon),
        "granularity": granularity,
        "days": days,
        "timezone": tz_name,
        "date_context": get_location_date_context(tz_name),
        "source": "Open-Meteo",
        "fetched_at": format_ist_timestamp(),
    }

    if granularity == "current":
        result["current"] = _build_current_block(payload.get("current") or {})
    elif granularity == "hourly":
        result["hourly"] = _build_hourly_block(payload.get("hourly") or {}, limit=days * 24)
    else:
        result["daily"] = _build_daily_block(payload.get("daily") or {})

    return result


MAX_THERMAL_GRID_POINTS = 36


async def get_thermal_grid(
    client: OpenMeteoClient,
    *,
    south: float,
    west: float,
    north: float,
    east: float,
    rows: int = 5,
    cols: int = 5,
) -> dict[str, Any]:
    """Fetch a 2D grid of 2 m air temperatures in one batched Open-Meteo request."""
    if rows < 2 or cols < 2 or rows * cols > MAX_THERMAL_GRID_POINTS:
        raise ValueError(
            f"Grid dimensions must be >= 2x2 and at most {MAX_THERMAL_GRID_POINTS} points."
        )
    if south >= north:
        raise ValueError("south must be less than north.")
    if west >= east:
        raise ValueError("west must be less than east.")

    lats = [round(south + (north - south) * r / (rows - 1), 3) for r in range(rows)]
    lons = [round(west + (east - west) * c / (cols - 1), 3) for c in range(cols)]

    grid_coords = [(lat, lon) for lat in lats for lon in lons]
    params = {
        "latitude": ",".join(str(lat) for lat, _ in grid_coords),
        "longitude": ",".join(str(lon) for _, lon in grid_coords),
        "current": "temperature_2m",
        "timezone": "auto",
    }

    batch = await client.get_json_batch(FORECAST_API_URL, params=params)
    points: list[dict[str, Any]] = []
    data_time: str | None = None

    for idx, (lat, lon) in enumerate(grid_coords):
        item = batch[idx] if idx < len(batch) else {}
        current = item.get("current") if isinstance(item, dict) else None
        temp = current.get("temperature_2m") if isinstance(current, dict) else None
        if data_time is None and isinstance(current, dict) and current.get("time"):
            data_time = str(current["time"])
        points.append(
            {
                "lat": lat,
                "lon": lon,
                "temperature_c": float(temp) if isinstance(temp, (int, float)) else None,
            }
        )

    return {
        "bounds": {"south": south, "west": west, "north": north, "east": east},
        "rows": rows,
        "cols": cols,
        "points": points,
        "data_time": data_time,
        "source": "Open-Meteo",
        "fetched_at": format_ist_timestamp(),
    }
