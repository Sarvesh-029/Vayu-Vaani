"""Tests for planner task CRUD, grouping, weather verdicts, and weather API failures."""

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import respx
from fastapi.testclient import TestClient

from app.api.chat import get_openmeteo_client
from app.config import Settings, get_settings
from app.main import create_app
from app.services.forecast import FORECAST_API_URL
from app.services.openmeteo_client import OpenMeteoClient
from app.services.task_weather import evaluate_daily_task, evaluate_hourly_task


def _make_client(tmp_path: Path) -> TestClient:
    db_url = f"sqlite:///{tmp_path / 'tasks_test.db'}"
    settings = Settings(groq_api_key="", app_env="test", database_url=db_url)
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_openmeteo_client] = lambda: OpenMeteoClient(
        cache_ttl_seconds=0,
        max_retries=0,
    )
    return TestClient(app)


def test_task_hourly_and_daily_verdict_rules() -> None:
    """Verify hourly and daily verdict rules, reasons, and missing data handling."""
    avoid_hourly = evaluate_hourly_task(
        {
            "time": "2026-12-28T17:00",
            "temperature_c": 26.0,
            "rain_probability_pct": 70,
            "precipitation_mm": 0.0,
            "wind_speed_kmh": 12.0,
            "uv_index": 2.0,
        },
        task_time="17:00",
    )
    assert avoid_hourly.status == "avoid"
    assert avoid_hourly.reason == "70% rain at 5 PM"

    risky_hourly = evaluate_hourly_task(
        {
            "time": "2026-12-28T17:00",
            "temperature_c": 26.0,
            "rain_probability_pct": 40,
            "precipitation_mm": 0.0,
            "wind_speed_kmh": 12.0,
            "uv_index": 2.0,
        },
        task_time="17:00",
    )
    assert risky_hourly.status == "risky"

    good_daily = evaluate_daily_task(
        {
            "date": "2026-12-29",
            "temp_max_c": 28.0,
            "temp_min_c": 16.0,
            "rain_probability_max_pct": 10,
            "precipitation_sum_mm": 0.0,
            "wind_speed_max_kmh": 10.0,
            "uv_index_max": 5.0,
        }
    )
    assert good_daily.status == "good"

    missing_daily = evaluate_daily_task(None)
    assert missing_daily.status == "no_forecast"
    assert missing_daily.label == "No forecast yet"

    incomplete_hourly = evaluate_hourly_task(
        {"time": "2026-12-28T17:00", "temperature_c": None, "wind_speed_kmh": 10.0},
        task_time="17:00",
    )
    assert incomplete_hourly.status == "no_forecast"


@respx.mock
def test_tasks_crud_and_grouping_with_mocked_openmeteo(tmp_path: Path) -> None:
    """Tasks support CRUD, timezone-aware grouping, and timed/untimed weather verdicts."""
    ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(ist).date()
    yesterday_str = (today - timedelta(days=1)).isoformat()
    today_str = today.isoformat()
    tomorrow_str = (today + timedelta(days=1)).isoformat()
    far_future_str = (today + timedelta(days=30)).isoformat()

    def _handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if "hourly" in params:
            return httpx.Response(
                200,
                json={
                    "latitude": 18.52,
                    "longitude": 73.85,
                    "timezone": "Asia/Kolkata",
                    "hourly": {
                        "time": [f"{today_str}T17:00"],
                        "temperature_2m": [25.0],
                        "precipitation_probability": [70],
                        "precipitation": [0.0],
                        "wind_speed_10m": [10.0],
                        "uv_index": [1.0],
                        "weather_code": [61],
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": [tomorrow_str],
                    "weather_code": [1],
                    "temperature_2m_max": [29.0],
                    "temperature_2m_min": [16.0],
                    "precipitation_sum": [0.0],
                    "precipitation_probability_max": [10],
                    "wind_speed_10m_max": [12.0],
                    "uv_index_max": [5.0],
                },
            },
        )

    respx.get(FORECAST_API_URL).mock(side_effect=_handler)
    client = _make_client(tmp_path)

    base_loc = {
        "location_name": "Pune",
        "lat": 18.52,
        "lon": 73.85,
        "timezone": "Asia/Kolkata",
        "is_outdoor": True,
    }

    r_today = client.post(
        "/api/tasks",
        json={**base_loc, "title": "Cricket", "date": today_str, "time": "17:00"},
    )
    assert r_today.status_code == 201
    cricket = r_today.json()
    assert cricket["group"] == "today"
    assert cricket["weather"]["status"] == "avoid"
    assert cricket["weather"]["reason"] == "70% rain at 5 PM"

    r_upcoming = client.post(
        "/api/tasks",
        json={**base_loc, "title": "Dry clothes", "date": tomorrow_str},
    )
    assert r_upcoming.status_code == 201
    assert r_upcoming.json()["group"] == "upcoming"
    assert r_upcoming.json()["weather"]["status"] == "good"

    r_far = client.post(
        "/api/tasks",
        json={**base_loc, "title": "Trip", "date": far_future_str},
    )
    assert r_far.status_code == 201
    assert r_far.json()["weather"]["status"] == "no_forecast"

    r_overdue = client.post(
        "/api/tasks",
        json={**base_loc, "title": "Old chore", "date": yesterday_str},
    )
    assert r_overdue.status_code == 201
    assert r_overdue.json()["group"] == "overdue"

    # Tick off cricket -> group becomes done
    r_patch = client.patch(
        f"/api/tasks/{cricket['id']}",
        json={"completed": True, "title": "Cricket practice"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["group"] == "done"
    assert r_patch.json()["title"] == "Cricket practice"

    r_list = client.get("/api/tasks")
    assert r_list.status_code == 200
    assert len(r_list.json()) == 4

    r_del = client.delete(f"/api/tasks/{cricket['id']}")
    assert r_del.status_code == 204
    assert len(client.get("/api/tasks").json()) == 3


@respx.mock
def test_tasks_load_and_save_when_weather_api_fails(tmp_path: Path) -> None:
    """Open-Meteo failures must not block saving, updating, or listing tasks."""
    respx.get(FORECAST_API_URL).mock(return_value=httpx.Response(503))
    client = _make_client(tmp_path)
    today_str = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()

    r_post = client.post(
        "/api/tasks",
        json={
            "title": "Evening walk",
            "date": today_str,
            "time": "18:00",
            "location_name": "Pune",
            "lat": 18.52,
            "lon": 73.85,
            "timezone": "Asia/Kolkata",
            "is_outdoor": True,
        },
    )
    assert r_post.status_code == 201
    created = r_post.json()
    assert created["weather"]["status"] == "weather_error"

    r_list = client.get("/api/tasks")
    assert r_list.status_code == 200
    assert len(r_list.json()) == 1
    assert r_list.json()[0]["weather"]["status"] == "weather_error"
