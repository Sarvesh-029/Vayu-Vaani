"""Tests for conversation CRUD, owner isolation, cascade delete, and chat history context."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agent.orchestrator import WeatherOrchestrator
from app.api.chat import get_orchestrator
from app.config import Settings, get_settings
from app.main import create_app
from app.models.db_models import Message
from app.services.forecast import FORECAST_API_URL
from app.services.geocoding import GEOCODING_API_URL
from app.services.openmeteo_client import OpenMeteoClient


def _completion(*, content: str | None = None, tool_calls: list[Any] | None = None) -> Any:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls or []))
        ]
    )


def _tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> Any:
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class _FakeCompletions:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _FakeGroqClient:
    def __init__(self, responses: list[Any]) -> None:
        self.completions = _FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


def _make_test_app(tmp_path: Path, fake_groq: _FakeGroqClient | None = None):
    db_path = tmp_path / "test_convos.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        groq_api_key="test-key",
        cache_ttl_seconds=0,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    if fake_groq is not None:
        om_client = OpenMeteoClient(cache_ttl_seconds=0)
        orchestrator = WeatherOrchestrator(
            api_key="test-key",
            model_name="test-model",
            openmeteo_client=om_client,
            openai_client=fake_groq,
        )
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator
    return app


def test_conversations_require_owner_header(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/conversations")
        assert resp.status_code == 400


def test_conversation_crud_and_owner_isolation(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path)
    owner_a = {"X-Owner-Id": "anon-owner-a"}
    owner_b = {"X-Owner-Id": "anon-owner-b"}

    with TestClient(app) as client:
        # Create two conversations for owner A
        c1 = client.post("/api/conversations", json={}, headers=owner_a)
        assert c1.status_code == 201
        c1_data = c1.json()
        assert c1_data["title"] == "New chat"
        assert c1_data["owner_id"] == "anon-owner-a"

        c2 = client.post("/api/conversations", json={"title": "Pune Rain"}, headers=owner_a)
        assert c2.status_code == 201
        c2_id = c2.json()["id"]

        # List for owner A returns newest first; owner B sees empty list
        list_a = client.get("/api/conversations", headers=owner_a).json()
        assert len(list_a) == 2
        assert list_a[0]["id"] == c2_id

        list_b = client.get("/api/conversations", headers=owner_b).json()
        assert list_b == []

        # Owner B cannot fetch, rename, or delete owner A's conversation
        assert client.get(f"/api/conversations/{c2_id}", headers=owner_b).status_code == 404
        assert (
            client.patch(
                f"/api/conversations/{c2_id}",
                json={"title": "Hacked"},
                headers=owner_b,
            ).status_code
            == 404
        )
        assert client.delete(f"/api/conversations/{c2_id}", headers=owner_b).status_code == 404

        # Owner A renames c1 -> moves to top of updated_at sort
        renamed = client.patch(
            f"/api/conversations/{c1_data['id']}",
            json={"title": "Mumbai Forecast"},
            headers=owner_a,
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Mumbai Forecast"

        # Owner A deletes c2
        deleted = client.delete(f"/api/conversations/{c2_id}", headers=owner_a)
        assert deleted.status_code == 204
        assert client.get(f"/api/conversations/{c2_id}", headers=owner_a).status_code == 404


@respx.mock
def test_chat_persists_weather_data_context_and_cascade_deletes(tmp_path: Path) -> None:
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
                "current": {
                    "time": "2027-01-01T14:00",
                    "temperature_2m": 29.4,
                    "apparent_temperature": 30.1,
                    "relative_humidity_2m": 48,
                    "precipitation": 0.0,
                    "rain": 0.0,
                    "weather_code": 1,
                    "wind_speed_10m": 11.2,
                    "uv_index": 6.0,
                },
            },
        )
    )

    fake_groq = _FakeGroqClient(
        [
            _completion(
                tool_calls=[
                    _tool_call("call_1", "geocode_location", {"query": "Pune"}),
                    _tool_call(
                        "call_2",
                        "get_forecast",
                        {"lat": 18.52, "lon": 73.85, "days": 1, "granularity": "current"},
                    ),
                ]
            ),
            _completion(content="Pune is currently 29.4°C and mainly clear."),
            _completion(content="Tomorrow in Pune will remain pleasant."),
        ]
    )

    app = _make_test_app(tmp_path, fake_groq=fake_groq)
    owner = {"X-Owner-Id": "anon-user-1"}

    with TestClient(app) as client:
        # 1. First chat auto-creates and auto-titles conversation
        r1 = client.post(
            "/api/chat",
            json={"message": "What is the weather in Pune right now?"},
            headers=owner,
        )
        assert r1.status_code == 200
        d1 = r1.json()
        convo_id = d1["conversation_id"]
        assert convo_id is not None
        assert d1["conversation_title"] == "What is the weather in Pune right now?"
        assert d1["weather_data"]["location"]["name"] == "Pune"
        assert d1["weather_data"]["current"]["temperature_c"] == 29.4

        # 2. Follow-up in same conversation sends previous turn as context
        r2 = client.post(
            "/api/chat",
            json={"conversation_id": convo_id, "message": "What about tomorrow?"},
            headers=owner,
        )
        assert r2.status_code == 200
        second_call_messages = fake_groq.completions.calls[-1]["messages"]
        assert any(
            m["role"] == "user" and m["content"] == "What is the weather in Pune right now?"
            for m in second_call_messages
        )
        assert any(
            m["role"] == "assistant"
            and m["content"] == "Pune is currently 29.4°C and mainly clear."
            for m in second_call_messages
        )

        # 3. Fetch conversation returns all 4 messages with persisted weather_data
        detail = client.get(f"/api/conversations/{convo_id}", headers=owner)
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert len(msgs) == 4
        assert msgs[1]["weather_data"]["current"]["temperature_c"] == 29.4

        # 4. Deleting conversation removes its messages
        del_resp = client.delete(f"/api/conversations/{convo_id}", headers=owner)
        assert del_resp.status_code == 204
        with app.state.session_factory() as db:
            remaining = db.scalars(
                select(Message).where(Message.conversation_id == convo_id)
            ).all()
            assert remaining == []
