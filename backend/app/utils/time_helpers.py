"""Timezone and timestamp formatting helpers."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

IST_TZ = ZoneInfo("Asia/Kolkata")


def format_ist_timestamp(dt: datetime | None = None) -> str:
    """Format a UTC or aware datetime as 'DD Mon YYYY HH:MM IST'."""
    target = dt or datetime.now(UTC)
    if target.tzinfo is None:
        target = target.replace(tzinfo=UTC)
    ist_dt = target.astimezone(IST_TZ)
    return ist_dt.strftime("%d %b %Y %H:%M IST")


def resolve_timezone(tz_name: str | None) -> ZoneInfo:
    """Return a ZoneInfo for tz_name, falling back to UTC if invalid or missing."""
    if not tz_name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def get_location_date_context(
    tz_name: str | None, now_utc: datetime | None = None
) -> dict[str, str]:
    """Return today's and tomorrow's dates in the location's timezone."""
    tz = resolve_timezone(tz_name)
    base_utc = now_utc or datetime.now(UTC)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=UTC)
    local_now = base_utc.astimezone(tz)
    return {
        "timezone": tz.key,
        "local_datetime": local_now.strftime("%Y-%m-%d %H:%M"),
        "today": local_now.date().isoformat(),
        "tomorrow": (local_now.date() + timedelta(days=1)).isoformat(),
    }
