"""Gemini function-calling orchestrator for Vayu-Vaani."""

import logging
from dataclasses import dataclass, field
from typing import Any

from google import genai
from google.genai import types

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import build_gemini_tools, execute_tool
from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

logger = logging.getLogger("vayu_vaani.orchestrator")

MAX_TOOL_ITERATIONS = 5


@dataclass(slots=True)
class OrchestratorResult:
    """Structured output from a single conversational turn."""

    reply: str
    tools_used: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=format_ist_timestamp)


class WeatherOrchestrator:
    """Coordinates Gemini tool calls and Open-Meteo data retrieval."""

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str,
        openmeteo_client: OpenMeteoClient,
        genai_client: Any | None = None,
    ) -> None:
        self._model_name = model_name
        self._openmeteo_client = openmeteo_client
        if genai_client is not None:
            self._genai_client = genai_client
        else:
            if not api_key.strip():
                raise ValueError("GEMINI_API_KEY is required to initialize WeatherOrchestrator.")
            self._genai_client = genai.Client(api_key=api_key)
        self._tools = build_gemini_tools()

    async def run(
        self,
        message: str,
        history: list[dict[str, str]] | None = None,
    ) -> OrchestratorResult:
        """Run the bounded tool-calling loop for a user message and return the final reply."""
        contents: list[types.Content] = []
        for turn in history or []:
            role = "model" if turn.get("role") == "assistant" else "user"
            text = turn.get("content", "")
            if text:
                contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))

        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))

        tools_used: list[str] = []
        sources: list[str] = []
        latest_timestamp = format_ist_timestamp()

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=self._tools,
            temperature=0.1,
        )

        for iteration in range(1, MAX_TOOL_ITERATIONS + 1):
            response = await self._genai_client.aio.models.generate_content(
                model=self._model_name,
                contents=contents,
                config=config,
            )

            function_calls = getattr(response, "function_calls", None) or []
            if not function_calls:
                reply_text = (getattr(response, "text", None) or "").strip()
                if not reply_text:
                    reply_text = (
                        "I could not generate a weather response right now. Please try again."
                    )
                return OrchestratorResult(
                    reply=reply_text,
                    tools_used=tools_used,
                    sources=sources,
                    timestamp=latest_timestamp,
                )

            # Record the model's tool-call turn before appending tool responses.
            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None) is not None:
                contents.append(candidates[0].content)

            response_parts: list[types.Part] = []
            for call in function_calls:
                tool_name = call.name
                tool_args = dict(call.args or {})
                logger.info("Iteration %d: calling tool %s", iteration, tool_name)
                result = await execute_tool(tool_name, tool_args, self._openmeteo_client)

                tools_used.append(tool_name)
                source_name = result.get("source")
                if source_name and source_name not in sources:
                    sources.append(source_name)
                if result.get("fetched_at"):
                    latest_timestamp = result["fetched_at"]

                response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response=result,
                        id=getattr(call, "id", None),
                    )
                )

            contents.append(types.Content(role="user", parts=response_parts))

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
