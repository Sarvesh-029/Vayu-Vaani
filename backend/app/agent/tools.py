"""Gemini tool declarations, Pydantic argument validation, and async dispatcher."""

import logging
from typing import Any, Literal

from google.genai import types
from pydantic import BaseModel, Field, ValidationError

from app.services.forecast import get_forecast
from app.services.geocoding import geocode_location
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError

logger = logging.getLogger("vayu_vaani.tools")


class GeocodeLocationArgs(BaseModel):
    """Arguments for geocoding a place name."""

    query: str = Field(..., min_length=1, max_length=120, description="City, town, or place name.")


class GetForecastArgs(BaseModel):
    """Arguments for fetching a weather forecast."""

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")
    days: int = Field(default=3, ge=1, le=16, description="Number of forecast days (1 to 16).")
    granularity: Literal["current", "hourly", "daily"] = Field(
        default="daily",
        description="Forecast detail level: 'current', 'hourly', or 'daily'.",
    )


def build_gemini_tools() -> list[types.Tool]:
    """Build Gemini FunctionDeclaration tool definitions from Pydantic schemas."""
    declarations = [
        types.FunctionDeclaration(
            name="geocode_location",
            description=(
                "Resolve a place name (city, town, village) to latitude, longitude, "
                "state/country, timezone, and ambiguity status. Always call this before "
                "weather tools when given a place name."
            ),
            parameters_json_schema=GeocodeLocationArgs.model_json_schema(),
        ),
        types.FunctionDeclaration(
            name="get_forecast",
            description=(
                "Fetch current conditions, hourly forecast, or daily forecast from Open-Meteo "
                "for the given latitude and longitude."
            ),
            parameters_json_schema=GetForecastArgs.model_json_schema(),
        ),
    ]
    return [types.Tool(function_declarations=declarations)]


async def execute_tool(
    name: str,
    args: dict[str, Any],
    client: OpenMeteoClient,
) -> dict[str, Any]:
    """Validate arguments with Pydantic and dispatch to the requested weather tool."""
    try:
        if name == "geocode_location":
            parsed = GeocodeLocationArgs.model_validate(args)
            return await geocode_location(client, parsed.query)

        if name == "get_forecast":
            parsed = GetForecastArgs.model_validate(args)
            return await get_forecast(
                client,
                lat=parsed.lat,
                lon=parsed.lon,
                days=parsed.days,
                granularity=parsed.granularity,
            )

        return {"error": f"Unknown tool '{name}'.", "retryable": False}

    except ValidationError as exc:
        logger.warning("Invalid arguments for tool %s: %s", name, exc.errors())
        msg = exc.errors()[0].get("msg", "validation failed")
        return {
            "error": f"Invalid arguments for {name}: {msg}",
            "retryable": False,
        }
    except OpenMeteoError as exc:
        logger.warning("Open-Meteo error in %s: %s", name, exc.message)
        return {"error": exc.message, "retryable": exc.retryable}
    except Exception as exc:
        logger.exception("Unexpected error in tool %s: %s", name, type(exc).__name__)
        return {"error": f"Unexpected failure in {name}.", "retryable": False}
