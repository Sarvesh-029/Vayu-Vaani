"""OpenAI-compatible tool declarations, Pydantic validation, and async dispatcher."""

import datetime
import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from app.services.activity_planner import ActivityType, check_activity_suitability
from app.services.air_quality import get_air_quality
from app.services.alerts import get_derived_alerts
from app.services.forecast import get_forecast
from app.services.geocoding import geocode_location
from app.services.historical import get_historical_weather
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


class GetHistoricalWeatherArgs(BaseModel):
    """Arguments for fetching historical aggregated weather stats."""

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")
    start_date: datetime.date = Field(..., description="Start date in YYYY-MM-DD format.")
    end_date: datetime.date = Field(..., description="End date in YYYY-MM-DD format.")

    @model_validator(mode="after")
    def validate_date_range(self) -> GetHistoricalWeatherArgs:
        """Ensure start_date is not after end_date."""
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date.")
        return self


class GetAirQualityArgs(BaseModel):
    """Arguments for fetching current air quality."""

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")


class GetDerivedAlertsArgs(BaseModel):
    """Arguments for evaluating rule-based weather and AQI advisories."""

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")
    days: int = Field(default=3, ge=1, le=7, description="Number of days to evaluate (1 to 7).")


class CheckActivityArgs(BaseModel):
    """Arguments for evaluating whether a time window is suitable for an activity."""

    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees.")
    activity: ActivityType = Field(
        ...,
        description=(
            "Activity type: 'drying_clothes', 'outdoor_sport', 'walking', or 'two_wheeler_travel'."
        ),
    )
    date: datetime.date = Field(
        ..., description="Target date in YYYY-MM-DD format (in location timezone)."
    )
    start_hour: int = Field(..., ge=0, le=23, description="Start hour (0-23, inclusive).")
    end_hour: int = Field(..., ge=0, le=23, description="End hour (0-23, inclusive).")

    @model_validator(mode="after")
    def validate_hour_range(self) -> CheckActivityArgs:
        """Ensure start_hour is not after end_hour."""
        if self.start_hour > self.end_hour:
            raise ValueError("start_hour must be on or before end_hour.")
        return self


def build_groq_tools() -> list[dict[str, Any]]:
    """Build OpenAI-compatible function tool definitions from Pydantic schemas."""
    declarations = [
        {
            "name": "geocode_location",
            "description": (
                "Resolve a place name (city, town, village) to latitude, longitude, "
                "state/country, timezone, and ambiguity status. Always call this before "
                "weather tools when given a place name."
            ),
            "parameters": GeocodeLocationArgs.model_json_schema(),
        },
        {
            "name": "get_forecast",
            "description": (
                "Fetch current conditions, hourly forecast, or daily forecast from Open-Meteo "
                "for the given latitude and longitude."
            ),
            "parameters": GetForecastArgs.model_json_schema(),
        },
        {
            "name": "get_historical_weather",
            "description": (
                "Fetch historical aggregated weather statistics (mean/max/min temperature, "
                "total rainfall, rainy days) for a date range."
            ),
            "parameters": GetHistoricalWeatherArgs.model_json_schema(),
        },
        {
            "name": "get_air_quality",
            "description": (
                "Fetch current air quality (US AQI, European AQI, PM2.5, PM10) for coordinates."
            ),
            "parameters": GetAirQualityArgs.model_json_schema(),
        },
        {
            "name": "get_derived_alerts",
            "description": (
                "Check threshold-based weather and air-quality advisories (heavy rain, heatwave, "
                "strong wind, poor AQI) for the next few days. Not official IMD warnings."
            ),
            "parameters": GetDerivedAlertsArgs.model_json_schema(),
        },
        {
            "name": "check_activity",
            "description": (
                "Evaluate whether a specific date and hour range in the location's timezone is "
                "good, risky, or should be avoided for an activity (drying_clothes, outdoor_sport, "
                "walking, two_wheeler_travel), returning numeric reasons and a better slot if any."
            ),
            "parameters": CheckActivityArgs.model_json_schema(),
        },
    ]
    return [{"type": "function", "function": declaration} for declaration in declarations]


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

        if name == "get_historical_weather":
            parsed = GetHistoricalWeatherArgs.model_validate(args)
            return await get_historical_weather(
                client,
                lat=parsed.lat,
                lon=parsed.lon,
                start_date=parsed.start_date.isoformat(),
                end_date=parsed.end_date.isoformat(),
            )

        if name == "get_air_quality":
            parsed = GetAirQualityArgs.model_validate(args)
            return await get_air_quality(client, lat=parsed.lat, lon=parsed.lon)

        if name == "get_derived_alerts":
            parsed = GetDerivedAlertsArgs.model_validate(args)
            return await get_derived_alerts(
                client, lat=parsed.lat, lon=parsed.lon, days=parsed.days
            )

        if name == "check_activity":
            parsed = CheckActivityArgs.model_validate(args)
            return await check_activity_suitability(
                client,
                lat=parsed.lat,
                lon=parsed.lon,
                activity=parsed.activity,
                target_date=parsed.date.isoformat(),
                start_hour=parsed.start_hour,
                end_hour=parsed.end_hour,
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
