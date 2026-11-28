"""Owner-local time for schedules and prompts; UTC for stored instants."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from hera.settings import settings


def owner_timezone() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def now() -> datetime:
    """Current time in the owner's configured timezone."""
    return datetime.now(owner_timezone())


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Normalize an instant; legacy naive database timestamps were UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def utc_iso(value: datetime) -> str:
    return as_utc(value).isoformat(timespec="seconds")


def prompt_context() -> str:
    current = now()
    offset = current.strftime("%z")
    offset = f"{offset[:3]}:{offset[3:]}" if offset else "unknown"
    return (
        "Current owner-local time: "
        f"{current.strftime('%A, %d %B %Y at %H:%M')} "
        f"({settings.timezone}, UTC{offset})."
    )
