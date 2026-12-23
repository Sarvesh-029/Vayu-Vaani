"""Scheduled derived-alert checker and Telegram Bot API notifier."""

import logging
from typing import Any

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models.db_models import SavedLocation
from app.services.alerts import ADVISORY_DISCLAIMER, OFFICIAL_GUIDANCE, get_derived_alerts
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError

logger = logging.getLogger("vayu_vaani.telegram_alerts")


def format_telegram_alert_message(location_name: str, alert_result: dict[str, Any]) -> str:
    """Format derived alerts for a location into a concise Telegram message."""
    alerts = alert_result.get("alerts") or []
    lines = [
        f"Vayu-Vaani Weather Update: {location_name}",
        ADVISORY_DISCLAIMER,
        "",
    ]
    for alert in alerts:
        lines.append(f"- [{alert.get('severity', 'info').upper()}] {alert.get('message')}")
    source = alert_result.get("source", "Open-Meteo")
    fetched_at = alert_result.get("fetched_at", "")
    lines.extend(["", OFFICIAL_GUIDANCE, f"Source: {source}, fetched {fetched_at}"])
    return "\n".join(lines)


async def send_telegram_message(
    *,
    bot_token: str,
    chat_id: str,
    text: str,
    timeout_seconds: float = 10.0,
    http_client: httpx.AsyncClient | None = None,
) -> bool:
    """Send a plain-text message via the Telegram Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    try:
        if http_client is not None:
            response = await http_client.post(url, json=payload, timeout=timeout_seconds)
        else:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(url, json=payload)
        if response.status_code >= 400:
            logger.warning("Telegram API returned HTTP %s", response.status_code)
            return False
        return True
    except httpx.RequestError as exc:
        logger.warning("Failed to send Telegram message: %s", type(exc).__name__)
        return False


async def check_saved_locations_and_notify(
    *,
    session_factory: sessionmaker[Session],
    om_client: OpenMeteoClient,
    bot_token: str,
    chat_id: str,
    http_client: httpx.AsyncClient | None = None,
) -> int:
    """Check all saved locations for derived alerts and send Telegram notifications."""
    if not bot_token.strip() or not chat_id.strip():
        return 0

    with session_factory() as db:
        locations = db.scalars(select(SavedLocation)).all()

    sent_count = 0
    for loc in locations:
        try:
            alert_result = await get_derived_alerts(om_client, lat=loc.lat, lon=loc.lon, days=2)
        except OpenMeteoError as exc:
            logger.warning("Alert check failed for %s: %s", loc.name, exc.message)
            continue

        if not alert_result.get("alerts"):
            continue

        message = format_telegram_alert_message(loc.name, alert_result)
        ok = await send_telegram_message(
            bot_token=bot_token,
            chat_id=chat_id,
            text=message,
            http_client=http_client,
        )
        if ok:
            sent_count += 1
    return sent_count


def start_alert_scheduler(
    *,
    settings: Settings,
    session_factory: sessionmaker[Session],
    om_client: OpenMeteoClient,
) -> AsyncIOScheduler | None:
    """Start APScheduler job when Telegram credentials are configured."""
    if not settings.telegram_bot_token.strip() or not settings.telegram_chat_id.strip():
        logger.info("Telegram alert scheduler disabled (TELEGRAM_BOT_TOKEN/CHAT_ID not set).")
        return None

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        check_saved_locations_and_notify,
        trigger="interval",
        minutes=max(15, settings.alert_check_interval_minutes),
        kwargs={
            "session_factory": session_factory,
            "om_client": om_client,
            "bot_token": settings.telegram_bot_token,
            "chat_id": settings.telegram_chat_id,
        },
        id="saved_locations_alert_check",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Started Telegram alert scheduler (interval=%d min).",
        max(15, settings.alert_check_interval_minutes),
    )
    return scheduler
