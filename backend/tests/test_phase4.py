"""Tests for Phase 4 Telegram alert scheduler and message formatting."""

from pathlib import Path

import httpx
import respx

from app.db import init_db
from app.models.db_models import SavedLocation
from app.services.air_quality import AIR_QUALITY_API_URL
from app.services.alerts import ADVISORY_DISCLAIMER
from app.services.forecast import FORECAST_API_URL
from app.services.openmeteo_client import OpenMeteoClient
from app.services.telegram_alerts import (
    check_saved_locations_and_notify,
    format_telegram_alert_message,
)


def test_format_telegram_alert_message_includes_disclaimer() -> None:
    """Telegram alert message includes derived advisory disclaimer and source line."""
    msg = format_telegram_alert_message(
        "Pune",
        {
            "alerts": [{"severity": "high", "message": "Very heavy rain forecast (120 mm)."}],
            "source": "Open-Meteo",
            "fetched_at": "23 Dec 2026 21:50 IST",
        },
    )
    assert "Pune" in msg
    assert ADVISORY_DISCLAIMER in msg
    assert "Source: Open-Meteo, fetched 23 Dec 2026 21:50 IST" in msg


@respx.mock
async def test_check_saved_locations_and_notify_sends_on_alert(tmp_path: Path) -> None:
    """Alert checker sends Telegram message only for saved locations with active alerts."""
    db_url = f"sqlite:///{tmp_path / 'telegram_test.db'}"
    session_factory = init_db(db_url)
    with session_factory() as db:
        db.add(
            SavedLocation(
                name="Mumbai",
                lat=19.07,
                lon=72.87,
                state="Maharashtra",
                country="India",
                timezone="Asia/Kolkata",
            )
        )
        db.commit()

    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "daily": {
                    "time": ["2026-12-24"],
                    "weather_code": [65],
                    "temperature_2m_max": [33.0],
                    "temperature_2m_min": [24.0],
                    "precipitation_sum": [90.0],
                    "precipitation_probability_max": [95],
                    "wind_speed_10m_max": [25.0],
                    "uv_index_max": [5.0],
                },
            },
        )
    )
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 19.07,
                "longitude": 72.87,
                "timezone": "Asia/Kolkata",
                "current": {"time": "2026-12-23T12:00", "us_aqi": 70, "pm2_5": 20.0, "pm10": 35.0},
            },
        )
    )
    tg_route = respx.post("https://api.telegram.org/botdummy-token/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    sent = await check_saved_locations_and_notify(
        session_factory=session_factory,
        om_client=OpenMeteoClient(cache_ttl_seconds=0),
        bot_token="dummy-token",
        chat_id="12345",
    )

    assert sent == 1
    assert tg_route.call_count == 1
