"""Rule-based activity suitability planner using hourly forecast and AQI."""

import asyncio
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.services.air_quality import get_air_quality
from app.services.forecast import get_forecast
from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

logger = logging.getLogger("vayu_vaani.activity_planner")

ActivityType = Literal[
    "drying_clothes",
    "outdoor_sport",
    "walking",
    "two_wheeler_travel",
]

ACTIVITY_THRESHOLDS_PATH = Path(__file__).resolve().parent.parent / "activity_thresholds.json"

VERDICT_RANK = {"good": 0, "risky": 1, "avoid": 2}


@lru_cache
def load_activity_thresholds() -> dict[str, dict[str, dict[str, float | None]]]:
    """Load activity suitability thresholds from activity_thresholds.json."""
    with ACTIVITY_THRESHOLDS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _parse_hour(iso_time: str | None) -> int | None:
    if not iso_time or "T" not in iso_time:
        return None
    try:
        return int(iso_time.split("T", 1)[1][:2])
    except ValueError:
        return None


def _parse_date(iso_time: str | None) -> str | None:
    if not iso_time or "T" not in iso_time:
        return None
    return iso_time.split("T", 1)[0]


def _worse_verdict(current: str, candidate: str) -> str:
    return candidate if VERDICT_RANK[candidate] > VERDICT_RANK[current] else current


def _check_max_threshold(
    *,
    metric: str,
    value: float | None,
    unit: str,
    limits: dict[str, float | None],
    reasons: list[dict[str, Any]],
    verdict: str,
    label: str,
) -> str:
    if value is None:
        return verdict
    avoid = limits.get("avoid")
    risky = limits.get("risky")
    if avoid is not None and value >= avoid:
        reasons.append(
            {
                "metric": metric,
                "level": "avoid",
                "value": value,
                "unit": unit,
                "threshold": avoid,
                "message": f"{label} is {value} {unit} (threshold >= {avoid} {unit}).".strip(),
            }
        )
        return _worse_verdict(verdict, "avoid")
    if risky is not None and value >= risky:
        reasons.append(
            {
                "metric": metric,
                "level": "risky",
                "value": value,
                "unit": unit,
                "threshold": risky,
                "message": f"{label} is {value} {unit} (threshold >= {risky} {unit}).".strip(),
            }
        )
        return _worse_verdict(verdict, "risky")
    return verdict


def _check_min_threshold(
    *,
    metric: str,
    value: float | None,
    unit: str,
    limits: dict[str, float | None],
    reasons: list[dict[str, Any]],
    verdict: str,
    label: str,
) -> str:
    if value is None:
        return verdict
    avoid = limits.get("avoid")
    risky = limits.get("risky")
    if avoid is not None and value <= avoid:
        reasons.append(
            {
                "metric": metric,
                "level": "avoid",
                "value": value,
                "unit": unit,
                "threshold": avoid,
                "message": f"{label} is {value} {unit} (threshold <= {avoid} {unit}).".strip(),
            }
        )
        return _worse_verdict(verdict, "avoid")
    if risky is not None and value <= risky:
        reasons.append(
            {
                "metric": metric,
                "level": "risky",
                "value": value,
                "unit": unit,
                "threshold": risky,
                "message": f"{label} is {value} {unit} (threshold <= {risky} {unit}).".strip(),
            }
        )
        return _worse_verdict(verdict, "risky")
    return verdict


def evaluate_hourly_window(
    records: list[dict[str, Any]],
    *,
    activity: ActivityType,
    us_aqi: float | int | None = None,
    thresholds: dict[str, dict[str, dict[str, float | None]]] | None = None,
) -> dict[str, Any]:
    """Evaluate a contiguous list of hourly records for an activity."""
    cfg_all = thresholds or load_activity_thresholds()
    cfg = cfg_all[activity]

    if not records:
        return {
            "verdict": "insufficient_data",
            "reasons": [
                {
                    "metric": "forecast",
                    "level": "unknown",
                    "message": (
                        "No hourly forecast records available for the requested time window."
                    ),
                }
            ],
            "metrics": {},
        }

    temps = [r["temperature_c"] for r in records if r.get("temperature_c") is not None]
    rain_probs = [
        r["rain_probability_pct"] for r in records if r.get("rain_probability_pct") is not None
    ]
    precips = [r["precipitation_mm"] for r in records if r.get("precipitation_mm") is not None]
    winds = [r["wind_speed_kmh"] for r in records if r.get("wind_speed_kmh") is not None]
    uvs = [r["uv_index"] for r in records if r.get("uv_index") is not None]

    # Never return "good" when core weather metrics are missing.
    if not temps or not winds or (not rain_probs and not precips):
        return {
            "verdict": "insufficient_data",
            "reasons": [
                {
                    "metric": "forecast",
                    "level": "unknown",
                    "message": "Required hourly weather fields are missing for this time window.",
                }
            ],
            "metrics": {},
        }

    max_rain_prob = max(rain_probs) if rain_probs else None
    max_precip = max(precips) if precips else None
    max_wind = max(winds)
    max_temp = max(temps)
    min_temp = min(temps)
    max_uv = max(uvs) if uvs else None

    verdict = "good"
    reasons: list[dict[str, Any]] = []

    verdict = _check_max_threshold(
        metric="rain_probability_pct",
        value=max_rain_prob,
        unit="%",
        limits=cfg["rain_probability_pct"],
        reasons=reasons,
        verdict=verdict,
        label="Rain probability",
    )
    verdict = _check_max_threshold(
        metric="precipitation_mm",
        value=max_precip,
        unit="mm",
        limits=cfg["precipitation_mm"],
        reasons=reasons,
        verdict=verdict,
        label="Precipitation",
    )
    verdict = _check_max_threshold(
        metric="wind_speed_kmh",
        value=max_wind,
        unit="km/h",
        limits=cfg["wind_speed_kmh"],
        reasons=reasons,
        verdict=verdict,
        label="Wind speed",
    )
    verdict = _check_max_threshold(
        metric="temperature_max_c",
        value=max_temp,
        unit="C",
        limits=cfg["temp_max_c"],
        reasons=reasons,
        verdict=verdict,
        label="Temperature",
    )
    verdict = _check_min_threshold(
        metric="temperature_min_c",
        value=min_temp,
        unit="C",
        limits=cfg["temp_min_c"],
        reasons=reasons,
        verdict=verdict,
        label="Temperature",
    )
    verdict = _check_max_threshold(
        metric="uv_index",
        value=max_uv,
        unit="",
        limits=cfg["uv_index"],
        reasons=reasons,
        verdict=verdict,
        label="UV index",
    )
    if us_aqi is not None:
        verdict = _check_max_threshold(
            metric="us_aqi",
            value=float(us_aqi),
            unit="US AQI",
            limits=cfg["us_aqi"],
            reasons=reasons,
            verdict=verdict,
            label="Air quality",
        )

    if verdict == "good":
        reasons.append(
            {
                "metric": "summary",
                "level": "good",
                "message": (
                    f"Conditions look favorable: {min_temp}–{max_temp} C, "
                    f"rain probability up to {max_rain_prob if max_rain_prob is not None else 0}%, "
                    f"wind up to {max_wind} km/h."
                ),
            }
        )

    return {
        "verdict": verdict,
        "reasons": reasons,
        "metrics": {
            "temp_min_c": min_temp,
            "temp_max_c": max_temp,
            "rain_probability_max_pct": max_rain_prob,
            "precipitation_max_mm": max_precip,
            "wind_speed_max_kmh": max_wind,
            "uv_index_max": max_uv,
            "us_aqi": us_aqi,
        },
    }


def _find_better_slot(
    day_records: list[dict[str, Any]],
    *,
    activity: ActivityType,
    requested_start: int,
    requested_end: int,
    requested_verdict: str,
    min_hour: int,
    current_hour: int | None,
    current_aqi: float | int | None,
) -> dict[str, Any] | None:
    if requested_verdict == "good":
        return None

    window_len = requested_end - requested_start + 1
    by_hour = {h: r for r in day_records if (h := _parse_hour(r.get("time"))) is not None}

    best: dict[str, Any] | None = None
    best_rank = VERDICT_RANK.get(requested_verdict, 3)

    for start_h in range(max(0, min_hour), 24 - window_len + 1):
        end_h = start_h + window_len - 1
        if start_h == requested_start and end_h == requested_end:
            continue
        window = [by_hour[h] for h in range(start_h, end_h + 1) if h in by_hour]
        if len(window) != window_len:
            continue

        apply_aqi = current_hour is not None and start_h <= current_hour <= end_h
        eval_res = evaluate_hourly_window(
            window,
            activity=activity,
            us_aqi=current_aqi if apply_aqi else None,
        )
        cand_verdict = eval_res["verdict"]
        if cand_verdict not in VERDICT_RANK:
            continue
        cand_rank = VERDICT_RANK[cand_verdict]
        if cand_rank < best_rank:
            best_rank = cand_rank
            best = {
                "start_hour": start_h,
                "end_hour": end_h,
                "verdict": cand_verdict,
                "metrics": eval_res["metrics"],
            }
            if cand_rank == 0:
                break

    return best


async def check_activity_suitability(
    client: OpenMeteoClient,
    *,
    lat: float,
    lon: float,
    activity: ActivityType,
    target_date: str,
    start_hour: int,
    end_hour: int,
) -> dict[str, Any]:
    """Evaluate whether a planned activity window is good, risky, or should be avoided."""
    forecast_res, aq_res = await asyncio.gather(
        get_forecast(client, lat=lat, lon=lon, days=7, granularity="hourly"),
        get_air_quality(client, lat=lat, lon=lon),
        return_exceptions=True,
    )

    if isinstance(forecast_res, BaseException):
        raise forecast_res

    date_context = forecast_res.get("date_context") or {}
    today = date_context.get("today")
    local_dt = date_context.get("local_datetime", "")
    current_hour: int | None = None
    if " " in local_dt:
        try:
            current_hour = int(local_dt.split(" ", 1)[1].split(":", 1)[0])
        except ValueError:
            current_hour = None

    hourly_all = forecast_res.get("hourly") or []
    day_records = [r for r in hourly_all if _parse_date(r.get("time")) == target_date]
    window_records = [
        r
        for r in day_records
        if (h := _parse_hour(r.get("time"))) is not None and start_hour <= h <= end_hour
    ]

    expected_hours = end_hour - start_hour + 1
    outside_forecast = len(day_records) == 0 or len(window_records) < expected_hours

    current_aqi: float | int | None = None
    if not isinstance(aq_res, BaseException):
        current_aqi = (aq_res.get("current") or {}).get("us_aqi")

    # Only apply current AQI reading when the requested window includes the current local hour.
    aqi_applied = (
        current_aqi is not None
        and today is not None
        and target_date == today
        and current_hour is not None
        and start_hour <= current_hour <= end_hour
    )

    if outside_forecast:
        return {
            "latitude": forecast_res.get("latitude", lat),
            "longitude": forecast_res.get("longitude", lon),
            "timezone": forecast_res.get("timezone", "UTC"),
            "date_context": date_context,
            "activity": activity,
            "date": target_date,
            "start_hour": start_hour,
            "end_hour": end_hour,
            "verdict": "insufficient_data",
            "outside_forecast": True,
            "aqi_applied": False,
            "reasons": [
                {
                    "metric": "forecast",
                    "level": "unknown",
                    "message": (
                        f"Hourly forecast data is not available for {target_date} "
                        f"{start_hour:02d}:00–{end_hour:02d}:59."
                    ),
                }
            ],
            "metrics": {},
            "better_slot": None,
            "source": forecast_res.get("source", "Open-Meteo"),
            "fetched_at": forecast_res.get("fetched_at") or format_ist_timestamp(),
        }

    eval_res = evaluate_hourly_window(
        window_records,
        activity=activity,
        us_aqi=current_aqi if aqi_applied else None,
    )

    min_hour = current_hour if (today == target_date and current_hour is not None) else 0
    better_slot = _find_better_slot(
        day_records,
        activity=activity,
        requested_start=start_hour,
        requested_end=end_hour,
        requested_verdict=eval_res["verdict"],
        min_hour=min_hour,
        current_hour=current_hour if today == target_date else None,
        current_aqi=current_aqi,
    )

    return {
        "latitude": forecast_res.get("latitude", lat),
        "longitude": forecast_res.get("longitude", lon),
        "timezone": forecast_res.get("timezone", "UTC"),
        "date_context": date_context,
        "activity": activity,
        "date": target_date,
        "start_hour": start_hour,
        "end_hour": end_hour,
        "verdict": eval_res["verdict"],
        "outside_forecast": False,
        "aqi_applied": aqi_applied,
        "aqi_note": (
            None if aqi_applied else "Current AQI reading was not applied to future or past hours."
        ),
        "reasons": eval_res["reasons"],
        "metrics": eval_res["metrics"],
        "better_slot": better_slot,
        "source": forecast_res.get("source", "Open-Meteo"),
        "fetched_at": forecast_res.get("fetched_at") or format_ist_timestamp(),
    }
