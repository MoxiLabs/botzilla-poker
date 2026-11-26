"""Date, time and timezone utilities for Botzilla."""

from datetime import datetime
from zoneinfo import ZoneInfo


def get_now_in_tz(tz_name: str = "Europe/Budapest") -> datetime:
    """Get current datetime in the specified timezone."""
    return datetime.now(ZoneInfo(tz_name))


def to_tz_aware(dt: datetime, tz_name: str = "Europe/Budapest") -> datetime:
    """Make datetime timezone aware in given timezone if naive, or convert if aware."""
    target_tz = ZoneInfo(tz_name)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=target_tz)
    return dt.astimezone(target_tz)


def get_discord_timestamp(dt: datetime, tz_name: str = "Europe/Budapest") -> int:
    """Get unix epoch timestamp for Discord <t:...:R> tags."""
    aware = to_tz_aware(dt, tz_name)
    return int(aware.timestamp())
