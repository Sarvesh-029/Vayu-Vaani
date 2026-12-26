"""Tests for weather tool execution, Groq orchestration, and chat persistence."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.agent.orchestrator import GROQ_BASE_URL, LLMIntegrationError, WeatherOrchestrator
from app.agent.tools import execute_tool
from app.api.chat import get_orchestrator
from app.config import Settings, get_settings
from app.main import create_app
from app.services.forecast import FORECAST_API_URL
from app.services.geocoding import GEOCODING_API_URL
from app.services.openmeteo_client import OpenMeteoClient


def completion(*, content: str | None = None, tool_calls: list[Any] | None = None) -> Any:
    """Build the small OpenAI completion shape consumed by the orchestrator."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls or []))
        ]
    )


def tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> Any:
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class FakeCompletions:
    """Fake OpenAI-compatible completions endpoint with scripted responses."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._responses.pop(0)


class FakeGroqClient:
    """Minimal AsyncOpenAI-shaped client for deterministic unit tests."""

    def __init__(self, responses: list[Any]) -> None:
        self.completions = FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


async def test_execute_tool_validation_error() -> None:
    """Invalid tool arguments return a structured non-retryable error."""
    result = await execute_tool(
        "get_forecast", {"lat": 999, "lon": 73.85}, OpenMeteoClient(cache_ttl_seconds=0)
    )
    assert "error" in result
    assert result["retryable"] is False


@respx.mock
async def test_orchestrator_executes_weather_tool_calls_then_returns_answer() -> None:
    """Geocode then forecast calls retain the original weather service behavior."""
    respx.get(GEOCODING_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Pune",
                        "latitude": 18.52,
                        "longitude": 73.85,
                        "admin1": "Maharashtra",
                        "country": "India",
                        "country_code": "IN",
                        "timezone": "Asia/Kolkata",
                        "population": 3124458,
                    }
                ]
            },
        )
    )
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-23"],
                    "weather_code": [61],
                    "temperature_2m_max": [27.0],
                    "temperature_2m_min": [16.0],
                    "precipitation_sum": [3.5],
                    "precipitation_probability_max": [70],
                    "wind_speed_10m_max": [14.0],
                    "uv_index_max": [5.5],
                },
            },
        )
    )

    fake_groq = FakeGroqClient(
        [
            completion(tool_calls=[tool_call("call-1", "geocode_location", {"query": "Pune"})]),
            completion(
                tool_calls=[
                    tool_call(
                        "call-2",
                        "get_forecast",
                        {
                            "lat": 18.52,
                            "lon": 73.85,
                            "days": 2,
                            "granularity": "daily",
                        },
                    )
                ]
            ),
            completion(
                content="Light rain is expected in Pune tomorrow with a 70% chance of rain."
            ),
        ]
    )
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        openai_client=fake_groq,
    )

    result = await orchestrator.run("Will it rain in Pune tomorrow?")
    assert "70%" in result.reply
    assert result.tools_used == ["geocode_location", "get_forecast"]
    assert "Open-Meteo" in result.sources
    assert "IST" in result.timestamp
    assert fake_groq.completions.calls[0]["tools"][0]["function"]["name"] == "geocode_location"
    assert fake_groq.completions.calls[1]["messages"][-1]["role"] == "tool"
    assert fake_groq.completions.calls[0]["messages"][0]["role"] == "system"


@respx.mock
async def test_orchestrator_handles_current_weekly_and_multilingual_answers() -> None:
    """Current conditions, weekly tool calls, and Hindi/English replies pass through."""
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-25T13:00",
                    "temperature_2m": 28.0,
                    "apparent_temperature": 29.0,
                    "relative_humidity_2m": 55,
                    "precipitation": 0.0,
                    "rain": 0.0,
                    "weather_code": 1,
                    "wind_speed_10m": 10.0,
                    "uv_index": 5.0,
                },
                "daily": {
                    "time": ["2026-12-23"],
                    "weather_code": [1],
                    "temperature_2m_max": [29.0],
                    "temperature_2m_min": [18.0],
                    "precipitation_sum": [0.0],
                    "precipitation_probability_max": [0],
                    "wind_speed_10m_max": [11.0],
                    "uv_index_max": [5.0],
                },
            },
        )
    )
    fake_groq = FakeGroqClient(
        [
            completion(
                tool_calls=[
                    tool_call(
                        "current",
                        "get_forecast",
                        {
                            "lat": 18.52,
                            "lon": 73.85,
                            "days": 1,
                            "granularity": "current",
                        },
                    )
                ]
            ),
            completion(content="Current weather in Pune is clear."),
            completion(
                tool_calls=[
                    tool_call(
                        "week",
                        "get_forecast",
                        {
                            "lat": 18.52,
                            "lon": 73.85,
                            "days": 7,
                            "granularity": "daily",
                        },
                    )
                ]
            ),
            completion(content="पुणे में इस सप्ताह मौसम साफ़ रहेगा।"),
        ]
    )
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        openai_client=fake_groq,
    )
    current = await orchestrator.run("What is the current weather in Pune?")
    weekly = await orchestrator.run("पुणे में इस सप्ताह मौसम कैसा रहेगा?")
    assert "Current weather" in current.reply
    assert current.tools_used == ["get_forecast"]
    assert "सप्ताह" in weekly.reply
    assert weekly.tools_used == ["get_forecast"]
    current_call = fake_groq.completions.calls[1]["messages"][-2]["tool_calls"][0]
    assert json.loads(current_call["function"]["arguments"])["granularity"] == "current"
    tool_message = fake_groq.completions.calls[3]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert '"daily"' in tool_message["content"]
    assert fake_groq.completions.calls[0]["tools"]
    forecast_call = fake_groq.completions.calls[3]["messages"][-2]["tool_calls"][0]
    assert json.loads(forecast_call["function"]["arguments"])["days"] == 7


async def test_orchestrator_stops_at_max_iterations() -> None:
    """Orchestrator aborts safely if the model keeps requesting tools."""
    looping_call = tool_call("c", "unknown_tool", {})
    fake_groq = FakeGroqClient([completion(tool_calls=[looping_call]) for _ in range(5)])
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        openai_client=fake_groq,
    )
    result = await orchestrator.run("Loop test")
    assert len(result.tools_used) == 5
    assert "too many steps" in result.reply.lower()


def test_groq_client_uses_required_endpoint_and_timeout() -> None:
    """The configured SDK client targets Groq's OpenAI-compatible endpoint."""
    orchestrator = WeatherOrchestrator(
        api_key="placeholder-not-a-real-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        timeout_seconds=7,
    )
    assert orchestrator._openai_client.base_url == GROQ_BASE_URL + "/"
    assert orchestrator._openai_client.timeout == 7


@pytest.mark.parametrize(
    ("failure", "expected_status"),
    [
        ("invalid_key", 502),
        ("rate_limit", 429),
        ("timeout", 504),
        ("malformed", 502),
    ],
)
async def test_provider_failures_map_to_safe_errors(failure: str, expected_status: int) -> None:
    """Invalid credentials, 429, timeout, and malformed payloads are classified safely."""
    from openai import AuthenticationError, RateLimitError

    request = httpx.Request("POST", GROQ_BASE_URL + "/chat/completions")
    response = httpx.Response(401, request=request)
    if failure == "invalid_key":
        raised: Exception = AuthenticationError("unauthorized", response=response, body={})
        responses = []
    elif failure == "rate_limit":
        raised = RateLimitError("limited", response=httpx.Response(429, request=request), body={})
        responses = []
    elif failure == "timeout":
        from openai import APITimeoutError

        raised = APITimeoutError(request=request)
        responses = []
    else:
        raised = RuntimeError("unused")
        responses = [SimpleNamespace(choices=[])]

    class FailingCompletions(FakeCompletions):
        async def create(self, **kwargs: Any) -> Any:
            if failure != "malformed":
                raise raised
            return await super().create(**kwargs)

    fake_groq = FakeGroqClient(responses)
    fake_groq.completions = FailingCompletions(responses)
    fake_groq.chat = SimpleNamespace(completions=fake_groq.completions)
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        openai_client=fake_groq,
    )
    with pytest.raises(LLMIntegrationError) as exc_info:
        await orchestrator.run("Weather in Pune?")
    assert exc_info.value.status_code == expected_status


def test_chat_endpoint_end_to_end_with_mocked_orchestrator(tmp_path: Path) -> None:
    """POST /api/chat returns ChatResponse and persists session history in SQLite."""
    settings = Settings(
        groq_api_key="test-key",
        groq_model="openai/gpt-oss-120b",
        database_url=f"sqlite:///{tmp_path / 'chat_test.db'}",
    )
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    fake_groq = FakeGroqClient(
        [completion(content="I only answer weather and air-quality questions.")]
    )
    fake_orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="openai/gpt-oss-120b",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        openai_client=fake_groq,
    )
    app.dependency_overrides[get_orchestrator] = lambda: fake_orchestrator

    client = TestClient(app)
    response = client.post(
        "/api/chat", json={"session_id": "sess-1", "message": "Who won the cricket match?"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "I only answer weather and air-quality questions."
    assert body["tools_used"] == []
    assert "IST" in body["timestamp"]
    history = client.get("/api/chat/sess-1")
    assert history.status_code == 200
    assert [row["role"] for row in history.json()] == ["user", "assistant"]


def test_chat_endpoint_reports_missing_groq_key(tmp_path: Path) -> None:
    """Missing server credentials fail closed with a useful 503 response."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'missing_key.db'}", groq_api_key="")
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    response = TestClient(app).post(
        "/api/chat", json={"session_id": "sess-1", "message": "Weather in Pune?"}
    )
    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]
