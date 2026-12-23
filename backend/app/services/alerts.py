"""Rule-based derived weather and air-quality advisories."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.air_quality import get_air_quality
from app.services.forecast import get_forecast
from app.services.openmeteo_client import OpenMeteoClient
from app.utils.time_helpers import format_ist_timestamp

ADVISORY_DISCLAIMER = "Advisory (derived from forecast, not an official IMD warning)"
OFFICIAL_GUIDANCE = "Follow IMD and local authorities for official weather warnings."
THRESHOLDS_PATH = Path(__file__).resolve().parent.parent / "alert_thresholds.json"


@lru_cache
def load_alert_thresholds() -> dict[str, float]:
    """Load derived advisory thresholds from alert_thresholds.json."""
    with THRESHOLDS_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return {str(k): float(v) for k, v in data.items()}


def evaluate_forecast_alerts(
    daily_records: list[dict[str, Any]],
    air_quality_current: dict[str, Any] | None,
    thresholds: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate daily forecast and current air-quality records against configured thresholds."""
    cfg = thresholds or load_alert_thresholds()
    alerts: list[dict[str, Any]] = []

    for day in daily_records:
        date = day.get("date")
        precip = day.get("precipitation_sum_mm")
        temp_max = day.get("temp_max_c")
        wind_max = day.get("wind_speed_max_kmh")

        if precip is not None:
            if precip >= cfg["very_heavy_rain_mm_per_day"]:
                alerts.append(
                    {
                        "type": "heavy_rain",
                        "severity": "high",
                        "date": date,
                        "metric_value": precip,
                        "unit": "mm",
                        "threshold": cfg["very_heavy_rain_mm_per_day"],
                        "message": f"Very heavy rain forecast ({precip} mm on {date}).",
                    }
                )
            elif precip >= cfg["heavy_rain_mm_per_day"]:
                alerts.append(
                    {
                        "type": "heavy_rain",
                        "severity": "moderate",
                        "date": date,
                        "metric_value": precip,
                        "unit": "mm",
                        "threshold": cfg["heavy_rain_mm_per_day"],
                        "message": f"Heavy rain forecast ({precip} mm on {date}).",
                    }
                )

        if temp_max is not None:
            if temp_max >= cfg["severe_heatwave_temp_max_c"]:
                alerts.append(
                    {
                        "type": "heatwave",
                        "severity": "high",
                        "date": date,
                        "metric_value": temp_max,
                        "unit": "C",
                        "threshold": cfg["severe_heatwave_temp_max_c"],
                        "message": f"Extreme heat forecast ({temp_max} C max on {date}).",
                    }
                )
            elif temp_max >= cfg["heatwave_temp_max_c"]:
                alerts.append(
                    {
                        "type": "heatwave",
                        "severity": "moderate",
                        "date": date,
                        "metric_value": temp_max,
                        "unit": "C",
                        "threshold": cfg["heatwave_temp_max_c"],
                        "message": (
                            f"Heatwave-level temperature forecast ({temp_max} C max on {date})."
                        ),
                    }
                )

        if wind_max is not None and wind_max >= cfg["strong_wind_kmh"]:
            alerts.append(
                {
                    "type": "strong_wind",
                    "severity": "moderate",
                    "date": date,
                    "metric_value": wind_max,
                    "unit": "km/h",
                    "threshold": cfg["strong_wind_kmh"],
                    "message": f"Strong winds forecast (up to {wind_max} km/h on {date}).",
                }
            )

    if air_quality_current:
        us_aqi = air_quality_current.get("us_aqi")
        if us_aqi is not None:
            if us_aqi >= cfg["very_poor_aqi_us"]:
                alerts.append(
                    {
                        "type": "poor_aqi",
                        "severity": "high",
                        "date": "current",
                        "metric_value": us_aqi,
                        "unit": "US AQI",
                        "threshold": cfg["very_poor_aqi_us"],
                        "message": f"Very poor air quality right now (US AQI {us_aqi}).",
                    }
                )
            elif us_aqi >= cfg["poor_aqi_us"]:
                alerts.append(
                    {
                        "type": "poor_aqi",
                        "severity": "moderate",
                        "date": "current",
                        "metric_value": us_aqi,
                        "unit": "US AQI",
                        "threshold": cfg["poor_aqi_us"],
                        "message": f"Poor air quality right now (US AQI {us_aqi}).",
                    }
                )

    return alerts


async def get_derived_alerts(
    client: OpenMeteoClient,
    *,
    lat: float,
    lon: float,
    days: int = 3,
) -> dict[str, Any]:
    """Compute threshold-based weather and air-quality advisories for a location."""
    forecast_data = await get_forecast(client, lat=lat, lon=lon, days=days, granularity="daily")
    aq_data = await get_air_quality(client, lat=lat, lon=lon)

    alerts = evaluate_forecast_alerts(
        forecast_data.get("daily") or [],
        aq_data.get("current"),
    )

    return {
        "latitude": forecast_data.get("latitude", lat),
        "longitude": forecast_data.get("longitude", lon),
        "timezone": forecast_data.get("timezone", "UTC"),
        "days": days,
        "disclaimer": ADVISORY_DISCLAIMER,
        "official_guidance": OFFICIAL_GUIDANCE,
        "alert_count": len(alerts),
        "alerts": alerts,
        "source": "Open-Meteo",
        "fetched_at": format_ist_timestamp(),
    }
