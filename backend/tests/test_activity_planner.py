"""Tests for the check_activity planner, thresholds, missing data, and AQI rules."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import respx

from app.agent.tools import build_groq_tools, execute_tool
from app.services.activity_planner import (
    check_activity_suitability,
    evaluate_hourly_window,
)
from app.services.air_quality import AIR_QUALITY_API_URL
from app.services.forecast import FORECAST_API_URL
from app.services.openmeteo_client import OpenMeteoClient


def _hour_record(
    hour: int,
    *,
    date_str: str = "2026-12-27",
    temp: float | None = 26.0,
    rain_prob: float | None = 10.0,
    precip: float | None = 0.0,
    wind: float | None = 12.0,
    uv: float | None = 3.0,
) -> dict:
    return {
        "time": f"{date_str}T{hour:02d}:00",
        "temperature_c": temp,
        "rain_probability_pct": rain_prob,
        "precipitation_mm": precip,
        "wind_speed_kmh": wind,
        "uv_index": uv,
        "weather_code": 1,
        "weather_description": "Mainly clear",
    }


def test_check_activity_tool_is_registered() -> None:
    """build_groq_tools exposes check_activity with required parameters."""
    tools = {t["function"]["name"]: t["function"] for t in build_groq_tools()}
    assert "check_activity" in tools
    props = tools["check_activity"]["parameters"]["properties"]
    for key in ("lat", "lon", "activity", "date", "start_hour", "end_hour"):
        assert key in props


def test_evaluate_hourly_window_verdicts_and_boundaries() -> None:
    """Verify good, risky, and avoid verdicts at exact threshold boundaries."""
    # drying_clothes: rain_probability_pct risky=30, avoid=60
    good_res = evaluate_hourly_window(
        [_hour_record(14, rain_prob=29)],
        activity="drying_clothes",
    )
    assert good_res["verdict"] == "good"

    risky_res = evaluate_hourly_window(
        [_hour_record(14, rain_prob=30)],
        activity="drying_clothes",
    )
    assert risky_res["verdict"] == "risky"
    assert any(
        r["metric"] == "rain_probability_pct" and r["value"] == 30 for r in risky_res["reasons"]
    )

    avoid_res = evaluate_hourly_window(
        [_hour_record(14, rain_prob=60)],
        activity="drying_clothes",
    )
    assert avoid_res["verdict"] == "avoid"
    assert any(
        r["metric"] == "rain_probability_pct" and r["value"] == 60 for r in avoid_res["reasons"]
    )


def test_evaluate_hourly_window_missing_data_never_returns_good() -> None:
    """Missing or empty hourly data must return insufficient_data, never good."""
    empty_res = evaluate_hourly_window([], activity="walking")
    assert empty_res["verdict"] == "insufficient_data"

    missing_fields_res = evaluate_hourly_window(
        [_hour_record(10, temp=None, wind=None)],
        activity="outdoor_sport",
    )
    assert missing_fields_res["verdict"] == "insufficient_data"


@respx.mock
async def test_check_activity_finds_better_slot_and_skips_current_aqi_for_later_hours() -> None:
    """Future hours do not use current AQI, and a better slot on the same day is returned."""
    # Mock 24 hours for tomorrow (or a day in forecast) where 14:00-15:00 is rainy (avoid)
    # and 08:00-09:00 is clear (good).
    target_day = (datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)).isoformat()
    times = [f"{target_day}T{h:02d}:00" for h in range(24)]
    rain_probs = [10] * 24
    precips = [0.0] * 24
    rain_probs[14] = 80
    rain_probs[15] = 75
    precips[14] = 3.0
    precips[15] = 2.5

    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "hourly": {
                    "time": times,
                    "temperature_2m": [27.0] * 24,
                    "precipitation_probability": rain_probs,
                    "precipitation": precips,
                    "wind_speed_10m": [10.0] * 24,
                    "uv_index": [3.0] * 24,
                    "weather_code": [1] * 24,
                },
            },
        )
    )
    # High current AQI right now should NOT be applied to tomorrow's hours
    respx.get(AIR_QUALITY_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-12-27T20:00",
                    "us_aqi": 250,
                    "pm2_5": 110.0,
                    "pm10": 150.0,
                },
            },
        )
    )

    client = OpenMeteoClient(cache_ttl_seconds=0, max_retries=0)
    result = await check_activity_suitability(
        client,
        lat=18.52,
        lon=73.85,
        activity="outdoor_sport",
        target_date=target_day,
        start_hour=14,
        end_hour=15,
    )

    assert result["verdict"] == "avoid"
    assert result["aqi_applied"] is False
    assert result["outside_forecast"] is False
    assert result["better_slot"] is not None
    assert result["better_slot"]["verdict"] == "good"
    assert result["better_slot"]["start_hour"] == 0
    assert result["better_slot"]["end_hour"] == 1


@respx.mock
async def test_check_activity_outside_forecast_returns_insufficient_data() -> None:
    """Dates outside the forecast horizon return outside_forecast=True and never good."""
    respx.get(FORECAST_API_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "latitude": 18.52,
                "longitude": 73.85,
                "timezone": "Asia/Kolkata",
                "hourly": {
                    "time": ["2026-12-27T10:00"],
                    "temperature_2m": [25.0],
                    "precipitation_probability": [10],
                    "precipitation": [0.0],
                    "wind_speed_10m": [10.0],
                    "uv_index": [3.0],
                    "weather_code": [1],
                },
            },
        )
    )
    respx.get(AIR_QUALITY_API_URL).mock(return_value=httpx.Response(503))

    client = OpenMeteoClient(cache_ttl_seconds=0, max_retries=0)
    result = await execute_tool(
        "check_activity",
        {
            "lat": 18.52,
            "lon": 73.85,
            "activity": "walking",
            "date": "2027-01-20",
            "start_hour": 17,
            "end_hour": 18,
        },
        client,
    )

    assert result["verdict"] == "insufficient_data"
    assert result["outside_forecast"] is True
