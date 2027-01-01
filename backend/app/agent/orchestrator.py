"""Groq/OpenAI-compatible function-calling orchestrator for Vayu-Vaani."""

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    OpenAIError,
    RateLimitError,
)

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import build_groq_tools, execute_tool
from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

logger = logging.getLogger("vayu_vaani.orchestrator")

MAX_TOOL_ITERATIONS = 5
GROQ_BASE_URL = "https://api.groq.com/openai/v1"


class LLMIntegrationError(Exception):
    """Safe, user-facing provider failure with an HTTP-compatible status code."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class OrchestratorResult:
    """Structured output from a single conversational turn."""

    reply: str
    tools_used: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=format_ist_timestamp)
    weather_data: dict[str, Any] | None = None


def _build_weather_data(
    *,
    location_info: dict[str, Any] | None,
    current_data: dict[str, Any] | None,
    daily_data: list[dict[str, Any]] | None,
    alerts_data: list[dict[str, Any]] | None,
    advisory_disclaimer: str | None,
    air_quality_data: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Assemble grounded weather card data strictly from real Open-Meteo tool outputs."""
    if not any([current_data, daily_data, alerts_data, air_quality_data]):
        return None

    card: dict[str, Any] = {}
    if location_info and location_info.get("name"):
        card["location"] = {
            "name": location_info["name"],
            "state": location_info.get("state"),
            "country": location_info.get("country"),
        }

    if current_data:
        card["current"] = {
            k: v
            for k, v in {
                "temperature_c": current_data.get("temperature_c"),
                "feels_like_c": current_data.get("feels_like_c"),
                "humidity_pct": current_data.get("humidity_pct"),
                "wind_speed_kmh": current_data.get("wind_speed_kmh"),
                "precipitation_mm": current_data.get("precipitation_mm"),
                "weather_code": current_data.get("weather_code"),
                "weather_description": current_data.get("weather_description"),
            }.items()
            if v is not None
        }

    if daily_data:
        card["forecast"] = [
            {
                k: v
                for k, v in {
                    "date": day.get("date"),
                    "temp_max_c": day.get("temp_max_c"),
                    "temp_min_c": day.get("temp_min_c"),
                    "rain_probability_max_pct": day.get("rain_probability_max_pct"),
                    "wind_speed_max_kmh": day.get("wind_speed_max_kmh"),
                    "weather_code": day.get("weather_code"),
                    "weather_description": day.get("weather_description"),
                }.items()
                if v is not None
            }
            for day in daily_data[:5]
        ]

    if alerts_data:
        card["alerts"] = alerts_data
        if advisory_disclaimer:
            card["advisory_disclaimer"] = advisory_disclaimer

    if air_quality_data:
        card["air_quality"] = {
            k: v
            for k, v in {
                "us_aqi": air_quality_data.get("us_aqi"),
                "aqi_category": air_quality_data.get("aqi_category"),
                "pm2_5_ugm3": air_quality_data.get("pm2_5_ugm3"),
            }.items()
            if v is not None
        }

    return card or None


class WeatherOrchestrator:
    """Coordinates Groq tool calls and existing Open-Meteo data retrieval."""

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str,
        openmeteo_client: OpenMeteoClient,
        timeout_seconds: float = 30.0,
        openai_client: Any | None = None,
    ) -> None:
        self._model_name = model_name
        self._openmeteo_client = openmeteo_client
        self._openai_client = openai_client or AsyncOpenAI(
            api_key=api_key,
            base_url=GROQ_BASE_URL,
            timeout=timeout_seconds,
        )
        self._tools = build_groq_tools()

    async def run(
        self,
        message: str,
        history: list[dict[str, str]] | None = None,
        default_location: dict[str, Any] | None = None,
    ) -> OrchestratorResult:
        """Run a bounded tool-calling loop and return the provider's final reply."""
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if default_location is not None:
            loc_name = default_location.get("name") or "User's current location"
            tz_hint = default_location.get("timezone") or "auto"
            messages.append(
                {
                    "role": "system",
                    "content": (
                        "USER DEFAULT LOCATION CONTEXT (use ONLY if the user does not name or "
                        "specify a city/place in their message; any city the user names ALWAYS "
                        f"overrides this): name={loc_name!r}, "
                        f"lat={default_location['lat']}, lon={default_location['lon']}, "
                        f"timezone={tz_hint!r}."
                    ),
                }
            )
        for turn in history or []:
            role = turn.get("role")
            text = turn.get("content", "")
            if role in {"assistant", "user"} and text:
                messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": message})

        tools_used: list[str] = []
        sources: list[str] = []
        latest_timestamp = format_ist_timestamp()
        location_info: dict[str, Any] | None = (
            {"name": default_location.get("name")}
            if default_location and default_location.get("name")
            else None
        )
        current_data: dict[str, Any] | None = None
        daily_data: list[dict[str, Any]] | None = None
        alerts_data: list[dict[str, Any]] | None = None
        advisory_disclaimer: str | None = None
        air_quality_data: dict[str, Any] | None = None

        for iteration in range(1, MAX_TOOL_ITERATIONS + 1):
            try:
                response = await self._openai_client.chat.completions.create(
                    model=self._model_name,
                    messages=messages,
                    tools=self._tools,
                    tool_choice="auto",
                    temperature=0.1,
                )
            except AuthenticationError as exc:
                logger.warning("Groq rejected the configured API credential.")
                raise LLMIntegrationError(
                    "The language-model API key is invalid or unauthorized.", 502
                ) from exc
            except RateLimitError as exc:
                logger.warning("Groq rate limit reached.")
                raise LLMIntegrationError(
                    "The language-model service is rate-limiting requests. "
                    "Please try again shortly.",
                    429,
                ) from exc
            except (APITimeoutError, TimeoutError) as exc:
                logger.warning("Groq request timed out.")
                raise LLMIntegrationError("The language-model request timed out.", 504) from exc
            except BadRequestError as exc:
                logger.warning("Groq rejected the model request (bad request/model configuration).")
                raise LLMIntegrationError(
                    "The language-model model or request is not available.", 502
                ) from exc
            except (APIConnectionError, APIStatusError, OpenAIError) as exc:
                logger.warning("Groq request failed (%s).", type(exc).__name__)
                raise LLMIntegrationError(
                    "The language-model service could not complete the request.", 502
                ) from exc

            try:
                choices = response.choices
                if not choices or choices[0].message is None:
                    raise ValueError("missing choice message")
                assistant_message = choices[0].message
                calls = assistant_message.tool_calls or []
            except (AttributeError, IndexError, TypeError, ValueError) as exc:
                logger.warning("Groq returned a malformed completion envelope.")
                raise LLMIntegrationError(
                    "The language-model service returned a malformed response.", 502
                ) from exc

            if not calls:
                content = assistant_message.content
                if content is not None and not isinstance(content, str):
                    logger.warning("Groq returned non-text assistant content.")
                    raise LLMIntegrationError(
                        "The language-model service returned a malformed response.", 502
                    )
                reply_text = (content or "").strip()
                if not reply_text:
                    raise LLMIntegrationError(
                        "The language-model service returned an empty response.", 502
                    )
                return OrchestratorResult(
                    reply=reply_text,
                    tools_used=tools_used,
                    sources=sources,
                    timestamp=latest_timestamp,
                    weather_data=_build_weather_data(
                        location_info=location_info,
                        current_data=current_data,
                        daily_data=daily_data,
                        alerts_data=alerts_data,
                        advisory_disclaimer=advisory_disclaimer,
                        air_quality_data=air_quality_data,
                    ),
                )

            # The assistant tool-call message must be included before tool responses.
            messages.append(
                {
                    "role": "assistant",
                    "content": assistant_message.content,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.function.name,
                                "arguments": call.function.arguments,
                            },
                        }
                        for call in calls
                    ],
                }
            )
            for call in calls:
                try:
                    tool_name = call.function.name
                    tool_args = json.loads(call.function.arguments)
                    if not isinstance(tool_args, dict):
                        raise ValueError("tool arguments are not an object")
                except (AttributeError, json.JSONDecodeError, TypeError, ValueError) as exc:
                    logger.warning("Groq returned malformed tool-call arguments.")
                    raise LLMIntegrationError(
                        "The language-model service returned malformed tool arguments.", 502
                    ) from exc

                logger.info("Iteration %d: calling tool %s", iteration, tool_name)
                result = await execute_tool(tool_name, tool_args, self._openmeteo_client)
                tools_used.append(tool_name)
                if not result.get("error"):
                    if tool_name == "geocode_location" and result.get("location"):
                        location_info = result["location"]
                    elif tool_name == "get_forecast":
                        if result.get("granularity") == "current" and result.get("current"):
                            current_data = result["current"]
                        elif result.get("granularity") == "daily" and result.get("daily"):
                            daily_data = result["daily"]
                    elif tool_name == "get_derived_alerts" and result.get("alerts"):
                        alerts_data = result["alerts"]
                        advisory_disclaimer = result.get("disclaimer")
                    elif tool_name == "get_air_quality" and result.get("current"):
                        air_quality_data = result["current"]
                source_name = result.get("source")
                if source_name and source_name not in sources:
                    sources.append(source_name)
                if result.get("fetched_at"):
                    latest_timestamp = result["fetched_at"]
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        logger.warning(
            "Reached max tool iterations (%d) without final answer.", MAX_TOOL_ITERATIONS
        )
        return OrchestratorResult(
            reply=(
                "I needed too many steps to look up that weather information and stopped for "
                "safety. Please try asking with a specific city name and date."
            ),
            tools_used=tools_used,
            sources=sources,
            timestamp=latest_timestamp,
        )
