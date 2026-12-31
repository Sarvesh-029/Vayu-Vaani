"""Dashboard and map current-weather endpoints backed by Open-Meteo."""

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.chat import get_openmeteo_client
from app.services.air_quality import get_air_quality
from app.services.alerts import get_derived_alerts
from app.services.forecast import MAX_THERMAL_GRID_POINTS, get_forecast, get_thermal_grid
from app.services.geocoding import reverse_geocode_coordinates
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError

logger = logging.getLogger("vayu_vaani.api.dashboard")

router = APIRouter(tags=["dashboard"])

LatQuery = Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude (-90 to 90)")]
LonQuery = Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude (-180 to 180)")]


def _error_detail(exc: BaseException) -> str:
    if isinstance(exc, OpenMeteoError):
        return exc.message
    return "Failed to fetch weather data from Open-Meteo."


@router.get(
    "/dashboard",
    summary="Fetch full weather dashboard data for coordinates",
)
async def get_dashboard(
    lat: LatQuery,
    lon: LonQuery,
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> dict[str, Any]:
    """Fetch current, 2-day hourly, 7-day daily forecast and air quality concurrently."""
    current_res, hourly_res, daily_res, air_res = await asyncio.gather(
        get_forecast(om_client, lat=lat, lon=lon, days=1, granularity="current"),
        get_forecast(om_client, lat=lat, lon=lon, days=2, granularity="hourly"),
        get_forecast(om_client, lat=lat, lon=lon, days=7, granularity="daily"),
        get_air_quality(om_client, lat=lat, lon=lon),
        return_exceptions=True,
    )

    for label, result in (
        ("current", current_res),
        ("hourly", hourly_res),
        ("daily", daily_res),
    ):
        if isinstance(result, BaseException):
            logger.warning("Dashboard %s forecast failed for (%s, %s): %s", label, lat, lon, result)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=_error_detail(result),
            )

    if isinstance(air_res, BaseException):
        logger.warning("Dashboard air quality failed for (%s, %s): %s", lat, lon, air_res)
        air_block = None
    else:
        air_block = air_res.get("current")

    return {
        "latitude": current_res.get("latitude", lat),
        "longitude": current_res.get("longitude", lon),
        "timezone": current_res.get("timezone") or daily_res.get("timezone") or "UTC",
        "date_context": current_res.get("date_context") or daily_res.get("date_context"),
        "current": current_res.get("current") or {},
        "hourly": hourly_res.get("hourly") or [],
        "daily": daily_res.get("daily") or [],
        "air": air_block,
        "source": current_res.get("source", "Open-Meteo"),
        "fetched_at": current_res.get("fetched_at"),
    }


@router.get(
    "/current",
    summary="Fetch current weather conditions for one map point",
)
async def get_current_weather(
    lat: LatQuery,
    lon: LonQuery,
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> dict[str, Any]:
    """Fetch current weather conditions for the given coordinates."""
    try:
        result = await get_forecast(om_client, lat=lat, lon=lon, days=1, granularity="current")
    except OpenMeteoError as exc:
        logger.warning("Current weather failed for (%s, %s): %s", lat, lon, exc.message)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.message,
        ) from exc

    return {
        "latitude": result.get("latitude", lat),
        "longitude": result.get("longitude", lon),
        "timezone": result.get("timezone") or "UTC",
        "current": result.get("current") or {},
        "source": result.get("source", "Open-Meteo"),
        "fetched_at": result.get("fetched_at"),
    }


@router.get(
    "/alerts",
    summary="Fetch rule-based derived weather and air-quality advisories",
)
async def get_alerts(
    lat: LatQuery,
    lon: LonQuery,
    days: Annotated[int, Query(ge=1, le=7)] = 3,
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> dict[str, Any]:
    """Evaluate derived weather and air-quality alerts for coordinates."""
    try:
        return await get_derived_alerts(om_client, lat=lat, lon=lon, days=days)
    except OpenMeteoError as exc:
        logger.warning("Alerts fetch failed for (%s, %s): %s", lat, lon, exc.message)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.message,
        ) from exc


@router.get(
    "/geocode/reverse",
    summary="Reverse geocode coordinates to a place name via Nominatim",
)
async def reverse_geocode(
    lat: LatQuery,
    lon: LonQuery,
) -> dict[str, Any]:
    """Resolve coordinates to a place name without storing or logging coordinates."""
    try:
        return await reverse_geocode_coordinates(lat, lon)
    except OpenMeteoError as exc:
        logger.warning("Reverse geocoding failed: %s", exc.message)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.message,
        ) from exc


@router.get(
    "/thermal-grid",
    summary="Fetch a batched 2m air temperature grid for the visible map bounds",
)
async def get_map_thermal_grid(
    south: Annotated[float, Query(ge=-90.0, le=90.0)],
    west: Annotated[float, Query(ge=-180.0, le=180.0)],
    north: Annotated[float, Query(ge=-90.0, le=90.0)],
    east: Annotated[float, Query(ge=-180.0, le=180.0)],
    rows: Annotated[int, Query(ge=2, le=6)] = 5,
    cols: Annotated[int, Query(ge=2, le=6)] = 5,
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> dict[str, Any]:
    """Fetch a bounded grid of 2 m air temperatures in one batched Open-Meteo call."""
    if south >= north or west >= east or rows * cols > MAX_THERMAL_GRID_POINTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Invalid grid bounds or size (south < north, west < east, "
                f"rows * cols <= {MAX_THERMAL_GRID_POINTS})."
            ),
        )
    try:
        return await get_thermal_grid(
            om_client,
            south=south,
            west=west,
            north=north,
            east=east,
            rows=rows,
            cols=cols,
        )
    except OpenMeteoError as exc:
        logger.warning("Thermal grid fetch failed: %s", exc.message)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.message,
        ) from exc
