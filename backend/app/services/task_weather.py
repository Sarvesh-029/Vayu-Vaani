"""Weather suitability evaluation for planner tasks."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.models.db_models import Task
from app.models.schemas import TaskResponse, TaskWeatherVerdict
from app.services.forecast import get_forecast
from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import resolve_timezone

logger = logging.getLogger("vayu_vaani.task_weather")

THRESHOLDS_PATH = Path(__file__).resolve().parent.parent / "task_thresholds.json"
VERDICT_RANK = {"good": 0, "risky": 1, "avoid": 2}
STATUS_LABELS = {
    "good": "Good",
    "risky": "Risky",
    "avoid": "Avoid",
    "no_forecast": "No forecast yet",
    "weather_error": "Weather unavailable",
}


@lru_cache
def load_task_thresholds() -> dict[str, dict[str, dict[str, float]]]:
    """Load task weather thresholds from task_thresholds.json."""
    with THRESHOLDS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def format_hour_12h(time_str: str) -> str:
    """Format 'HH:MM' into a compact 12-hour string such as '5 PM' or '5:30 PM'."""
    hour_str, minute_str = time_str.split(":", 1)
    hour = int(hour_str)
    minute = int(minute_str)
    suffix = "AM" if hour < 12 else "PM"
    hour_12 = hour % 12 or 12
    if minute == 0:
        return f"{hour_12} {suffix}"
    return f"{hour_12}:{minute:02d} {suffix}"


def compute_task_group(
    *,
    task_date: str,
    completed: bool,
    tz_name: str,
    now_utc: datetime | None = None,
) -> Literal["overdue", "today", "upcoming", "done"]:
    """Assign a task to overdue, today, upcoming, or done using its location timezone."""
    if completed:
        return "done"
    tz = resolve_timezone(tz_name)
    base = now_utc or datetime.now(UTC)
    if base.tzinfo is None:
        base = base.replace(tzinfo=UTC)
    today_str = base.astimezone(tz).date().isoformat()
    if task_date < today_str:
        return "overdue"
    if task_date == today_str:
        return "today"
    return "upcoming"


def _apply_max(
    verdict: str,
    reasons: list[tuple[int, str]],
    value: float | None,
    limits: dict[str, float],
    text: str,
) -> str:
    if value is None:
        return verdict
    if value >= limits["avoid"]:
        reasons.append((2, text))
        return "avoid"
    if value >= limits["risky"]:
        reasons.append((1, text))
        return "risky" if VERDICT_RANK[verdict] < 1 else verdict
    return verdict


def _apply_min(
    verdict: str,
    reasons: list[tuple[int, str]],
    value: float | None,
    limits: dict[str, float],
    text: str,
) -> str:
    if value is None:
        return verdict
    if value <= limits["avoid"]:
        reasons.append((2, text))
        return "avoid"
    if value <= limits["risky"]:
        reasons.append((1, text))
        return "risky" if VERDICT_RANK[verdict] < 1 else verdict
    return verdict


def evaluate_hourly_task(
    record: dict[str, Any] | None,
    *,
    task_time: str,
    thresholds: dict[str, dict[str, float]] | None = None,
) -> TaskWeatherVerdict:
    """Evaluate a timed outdoor task against hourly forecast data."""
    if not record:
        return TaskWeatherVerdict(
            status="no_forecast",
            label=STATUS_LABELS["no_forecast"],
            reason="Date is outside the forecast range.",
        )

    temp = record.get("temperature_c")
    rain_prob = record.get("rain_probability_pct")
    precip = record.get("precipitation_mm")
    wind = record.get("wind_speed_kmh")
    uv = record.get("uv_index")

    if temp is None or wind is None or (rain_prob is None and precip is None):
        return TaskWeatherVerdict(
            status="no_forecast",
            label=STATUS_LABELS["no_forecast"],
            reason="Forecast data is unavailable for this hour.",
        )

    cfg = thresholds or load_task_thresholds()["hourly"]
    time_label = format_hour_12h(task_time)
    verdict = "good"
    reasons: list[tuple[int, str]] = []

    verdict = _apply_max(
        verdict,
        reasons,
        rain_prob,
        cfg["rain_probability_pct"],
        f"{int(round(rain_prob))}% rain at {time_label}" if rain_prob is not None else "",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        precip,
        cfg["precipitation_mm"],
        f"{precip:.1f} mm rain at {time_label}" if precip is not None else "",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        wind,
        cfg["wind_speed_kmh"],
        f"{int(round(wind))} km/h wind at {time_label}",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        temp,
        cfg["temp_max_c"],
        f"{temp:.0f}°C heat at {time_label}",
    )
    verdict = _apply_min(
        verdict,
        reasons,
        temp,
        cfg["temp_min_c"],
        f"{temp:.0f}°C cold at {time_label}",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        uv,
        cfg["uv_index"],
        f"UV {uv:.1f} at {time_label}" if uv is not None else "",
    )

    if reasons:
        reasons.sort(key=lambda item: item[0], reverse=True)
        reason_text = reasons[0][1]
    else:
        rain_txt = f"{int(round(rain_prob))}% rain" if rain_prob is not None else "dry"
        reason_text = f"{temp:.0f}°C, {rain_txt} at {time_label}"

    return TaskWeatherVerdict(status=verdict, label=STATUS_LABELS[verdict], reason=reason_text)


def evaluate_daily_task(
    record: dict[str, Any] | None,
    *,
    thresholds: dict[str, dict[str, float]] | None = None,
) -> TaskWeatherVerdict:
    """Evaluate an untimed outdoor task against daily forecast data."""
    if not record:
        return TaskWeatherVerdict(
            status="no_forecast",
            label=STATUS_LABELS["no_forecast"],
            reason="Date is outside the forecast range.",
        )

    temp_max = record.get("temp_max_c")
    temp_min = record.get("temp_min_c")
    rain_prob = record.get("rain_probability_max_pct")
    precip = record.get("precipitation_sum_mm")
    wind = record.get("wind_speed_max_kmh")
    uv = record.get("uv_index_max")

    if temp_max is None or wind is None or (rain_prob is None and precip is None):
        return TaskWeatherVerdict(
            status="no_forecast",
            label=STATUS_LABELS["no_forecast"],
            reason="Daily forecast data is unavailable for this date.",
        )

    cfg = thresholds or load_task_thresholds()["daily"]
    verdict = "good"
    reasons: list[tuple[int, str]] = []

    verdict = _apply_max(
        verdict,
        reasons,
        rain_prob,
        cfg["rain_probability_pct"],
        f"{int(round(rain_prob))}% rain chance" if rain_prob is not None else "",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        precip,
        cfg["precipitation_mm"],
        f"{precip:.1f} mm rain expected" if precip is not None else "",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        wind,
        cfg["wind_speed_kmh"],
        f"{int(round(wind))} km/h max wind",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        temp_max,
        cfg["temp_max_c"],
        f"{temp_max:.0f}°C max heat",
    )
    verdict = _apply_min(
        verdict,
        reasons,
        temp_min,
        cfg["temp_min_c"],
        f"{temp_min:.0f}°C min cold" if temp_min is not None else "",
    )
    verdict = _apply_max(
        verdict,
        reasons,
        uv,
        cfg["uv_index"],
        f"UV {uv:.1f} max" if uv is not None else "",
    )

    if reasons:
        reasons.sort(key=lambda item: item[0], reverse=True)
        reason_text = reasons[0][1]
    else:
        rain_txt = f"{int(round(rain_prob))}% rain" if rain_prob is not None else "dry"
        reason_text = f"{temp_max:.0f}°C max, {rain_txt}"

    return TaskWeatherVerdict(status=verdict, label=STATUS_LABELS[verdict], reason=reason_text)


def _find_hourly_record(hourly: list[dict[str, Any]], date_str: str, time_str: str) -> dict | None:
    hour_prefix = f"{date_str}T{time_str.split(':', 1)[0]}:"
    for item in hourly:
        if (item.get("time") or "").startswith(hour_prefix):
            return item
    return None


def _find_daily_record(daily: list[dict[str, Any]], date_str: str) -> dict | None:
    for item in daily:
        if item.get("date") == date_str:
            return item
    return None


async def enrich_tasks_with_weather(
    tasks: list[Task],
    om_client: OpenMeteoClient,
    *,
    now_utc: datetime | None = None,
) -> list[TaskResponse]:
    """Compute groups and weather verdicts for tasks without failing on Open-Meteo errors."""
    groups = {
        task.id: compute_task_group(
            task_date=task.task_date,
            completed=task.completed,
            tz_name=task.timezone,
            now_utc=now_utc,
        )
        for task in tasks
    }

    fetch_keys: dict[tuple[float, float, str], tuple[float, float, str]] = {}
    for task in tasks:
        if task.completed or not task.is_outdoor or groups[task.id] == "overdue":
            continue
        granularity = "hourly" if task.task_time else "daily"
        key = (round(task.lat, 3), round(task.lon, 3), granularity)
        fetch_keys.setdefault(key, (task.lat, task.lon, granularity))

    forecast_map: dict[tuple[float, float, str], dict[str, Any] | BaseException] = {}
    if fetch_keys:
        keys_list = list(fetch_keys.keys())
        results = await asyncio.gather(
            *(
                get_forecast(
                    om_client,
                    lat=fetch_keys[k][0],
                    lon=fetch_keys[k][1],
                    days=16,
                    granularity=fetch_keys[k][2],  # type: ignore[arg-type]
                )
                for k in keys_list
            ),
            return_exceptions=True,
        )
        for k, res in zip(keys_list, results, strict=True):
            forecast_map[k] = res

    responses: list[TaskResponse] = []
    for task in tasks:
        group = groups[task.id]
        weather: TaskWeatherVerdict | None = None

        if not task.completed and task.is_outdoor:
            if group == "overdue":
                weather = TaskWeatherVerdict(
                    status="no_forecast",
                    label=STATUS_LABELS["no_forecast"],
                    reason="Task date is in the past.",
                )
            else:
                granularity = "hourly" if task.task_time else "daily"
                key = (round(task.lat, 3), round(task.lon, 3), granularity)
                res = forecast_map.get(key)
                if isinstance(res, BaseException) or res is None:
                    logger.warning("Task %s weather fetch failed: %s", task.id, res)
                    weather = TaskWeatherVerdict(
                        status="weather_error",
                        label=STATUS_LABELS["weather_error"],
                        reason="Could not fetch forecast right now.",
                    )
                elif task.task_time:
                    record = _find_hourly_record(
                        res.get("hourly") or [], task.task_date, task.task_time
                    )
                    weather = evaluate_hourly_task(record, task_time=task.task_time)
                else:
                    record = _find_daily_record(res.get("daily") or [], task.task_date)
                    weather = evaluate_daily_task(record)

        responses.append(
            TaskResponse(
                id=task.id,
                title=task.title,
                date=task.task_date,
                time=task.task_time,
                location_name=task.location_name,
                lat=task.lat,
                lon=task.lon,
                timezone=task.timezone,
                is_outdoor=task.is_outdoor,
                completed=task.completed,
                group=group,
                weather=weather,
                created_at=task.created_at,
                updated_at=task.updated_at,
            )
        )

    return responses
