"""Tests for tool execution, Gemini orchestrator loop, and POST /api/chat."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import respx
from fastapi.testclient import TestClient

from app.agent.orchestrator import WeatherOrchestrator
from app.agent.tools import execute_tool
from app.api.chat import get_orchestrator
from app.config import Settings, get_settings
from app.main import create_app
from app.services.forecast import FORECAST_API_URL
from app.services.geocoding import GEOCODING_API_URL
from app.services.openmeteo_client import OpenMeteoClient


class FakeModels:
    """Fake async Gemini models client returning pre-scripted responses."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._responses.pop(0)


class FakeGenAIClient:
    """Minimal stand-in for google.genai.Client with .aio.models."""

    def __init__(self, responses: list[Any]) -> None:
        self.models = FakeModels(responses)
        self.aio = SimpleNamespace(models=self.models)


async def test_execute_tool_validation_error() -> None:
    """Invalid tool arguments return a structured non-retryable error."""
    client = OpenMeteoClient(cache_ttl_seconds=0)
    result = await execute_tool("get_forecast", {"lat": 999, "lon": 73.85}, client)
    assert "error" in result
    assert result["retryable"] is False


@respx.mock
async def test_orchestrator_executes_tool_calls_then_returns_answer() -> None:
    """Orchestrator runs geocode -> forecast tool calls and returns the final grounded text."""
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

    step1 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(id="call-1", name="geocode_location", args={"query": "Pune"})
        ],
        candidates=[SimpleNamespace(content=None)],
        text="",
    )
    step2 = SimpleNamespace(
        function_calls=[
            SimpleNamespace(
                id="call-2",
                name="get_forecast",
                args={"lat": 18.52, "lon": 73.85, "days": 2, "granularity": "daily"},
            )
        ],
        candidates=[SimpleNamespace(content=None)],
        text="",
    )
    step3 = SimpleNamespace(
        function_calls=[],
        candidates=[],
        text="Light rain is expected in Pune tomorrow with a 70% chance of rain.",
    )

    fake_genai = FakeGenAIClient([step1, step2, step3])
    om_client = OpenMeteoClient(cache_ttl_seconds=0)
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="gemini-3.8-flash",
        openmeteo_client=om_client,
        genai_client=fake_genai,
    )

    result = await orchestrator.run("Will it rain in Pune tomorrow?")
    assert "70%" in result.reply
    assert result.tools_used == ["geocode_location", "get_forecast"]
    assert "Open-Meteo" in result.sources
    assert "IST" in result.timestamp


async def test_orchestrator_stops_at_max_iterations() -> None:
    """Orchestrator aborts safely if the model keeps requesting tools past MAX_TOOL_ITERATIONS."""
    looping_call = SimpleNamespace(
        function_calls=[SimpleNamespace(id="c", name="unknown_tool", args={})],
        candidates=[SimpleNamespace(content=None)],
        text="",
    )
    fake_genai = FakeGenAIClient([looping_call] * 6)
    orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="gemini-3.8-flash",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        genai_client=fake_genai,
    )

    result = await orchestrator.run("Loop test")
    assert len(result.tools_used) == 5
    assert "too many steps" in result.reply.lower()


def test_chat_endpoint_end_to_end_with_mocked_orchestrator(tmp_path: Path) -> None:
    """POST /api/chat returns ChatResponse and persists session history in SQLite."""
    db_url = f"sqlite:///{tmp_path / 'chat_test.db'}"
    settings = Settings(
        gemini_api_key="test-key",
        gemini_model="gemini-3.8-flash",
        database_url=db_url,
    )
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings

    fake_genai = FakeGenAIClient(
        [
            SimpleNamespace(
                function_calls=[],
                candidates=[],
                text="I only answer weather and air-quality questions.",
            )
        ]
    )
    fake_orchestrator = WeatherOrchestrator(
        api_key="test-key",
        model_name="gemini-3.8-flash",
        openmeteo_client=OpenMeteoClient(cache_ttl_seconds=0),
        genai_client=fake_genai,
    )
    app.dependency_overrides[get_orchestrator] = lambda: fake_orchestrator

    client = TestClient(app)
    response = client.post(
        "/api/chat",
        json={"session_id": "sess-1", "message": "Who won the cricket match?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "I only answer weather and air-quality questions."
    assert body["tools_used"] == []
    assert "IST" in body["timestamp"]

    history_resp = client.get("/api/chat/sess-1")
    assert history_resp.status_code == 200
    history = history_resp.json()
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert history[1]["role"] == "assistant"
