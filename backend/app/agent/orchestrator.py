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
