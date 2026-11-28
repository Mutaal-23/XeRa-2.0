"""Reminders: natural-language schedules for commitments.

A small, deterministic parser for the common ways the owner phrases a reminder.
It is not a cron engine; it covers the cases that matter for a companion:

- "in 10 minutes" / "in 2 hours" / "in 3 days"  → one-off
- "at 5pm" / "at 17:30"                          → next occurrence today or tomorrow
- "tomorrow at 9am"                              → one-off tomorrow
- "every 2 hours" / "every 30 minutes"           → recurring interval
- "every day at 9" / "daily at 9"                → recurring daily
- "every weekday at 9"                           → recurring weekdays

Anything else becomes an undated commitment (a list item with no due time).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from hera.clock import as_utc, utc_iso
from hera.clock import now as owner_now

_WEEKDAYS = {0, 1, 2, 3, 4}  # Monday..Friday


@dataclass(frozen=True)
class Schedule:
    due_at: datetime | None
    recurrence: str | None  # None for one-off / undated; otherwise "kind:n"


_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE)
_IN_RE = re.compile(r"\bin\s+(\d+)\s*(minutes?|mins?|hours?|hrs?|days?)\b", re.IGNORECASE)
_EVERY_INTERVAL_RE = re.compile(r"\bevery\s+(\d+)\s*(hours?|hrs?|minutes?|mins?)\b", re.IGNORECASE)


def _parse_time(text: str) -> tuple[int, int] | None:
    """Return (hour, minute) from the first clock time in ``text``, or None."""
    match = _TIME_RE.search(text)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _at(day: datetime, hour: int, minute: int) -> datetime:
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def _next_daily(now: datetime, hour: int, minute: int) -> datetime:
    candidate = _at(now, hour, minute)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def _next_weekday(now: datetime, hour: int, minute: int) -> datetime:
    candidate = _at(now, hour, minute)
    while candidate.weekday() not in _WEEKDAYS or candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def parse_schedule(text: str, now: datetime | None = None) -> Schedule:
    now = now or owner_now()
    low = text.lower()

    interval = _EVERY_INTERVAL_RE.search(low)
    if interval:
        n = int(interval.group(1))
        unit = interval.group(2)
        kind = "hourly" if unit.startswith("h") else "minutely"
        return Schedule(now, f"{kind}:{n}")

    if "weekday" in low:
        t = _parse_time(low) or (9, 0)
        return Schedule(_next_weekday(now, *t), f"weekdays:{t[0]:02d}:{t[1]:02d}")

    if "every day" in low or "daily" in low:
        t = _parse_time(low) or (9, 0)
        return Schedule(_next_daily(now, *t), f"daily:{t[0]:02d}:{t[1]:02d}")

    if "tomorrow" in low:
        t = _parse_time(low) or (9, 0)
        day = now + timedelta(days=1)
        return Schedule(_at(day, *t), None)

    relative = _IN_RE.search(low)
    if relative:
        n = int(relative.group(1))
        unit = relative.group(2)
        if unit.startswith("min"):
            delta = timedelta(minutes=n)
        elif unit.startswith("h"):
            delta = timedelta(hours=n)
        else:
            delta = timedelta(days=n)
        return Schedule(now + delta, None)

    t = _parse_time(low)
    if t:
        return Schedule(_next_daily(now, *t), None)

    return Schedule(None, None)


def next_due(schedule: Schedule, now: datetime | None = None) -> datetime | None:
    """Next occurrence of a recurring schedule, or the one-off due time."""
    now = now or owner_now()
    if not schedule.recurrence:
        return schedule.due_at
    kind, _, arg = schedule.recurrence.partition(":")
    if kind == "hourly":
        return now + timedelta(hours=int(arg))
    if kind == "minutely":
        return now + timedelta(minutes=int(arg))
    if kind == "daily":
        h, m = map(int, arg.split(":"))
        return _next_daily(now, h, m)
    if kind == "weekdays":
        h, m = map(int, arg.split(":"))
        return _next_weekday(now, h, m)
    return None


def fire_due(memory, now: datetime | None = None) -> list[dict]:
    """Return commitments that are due now, rolling recurring ones forward.

    A one-off commitment fires once and is marked done. A recurring one fires
    and is rescheduled to its next occurrence, so it never fires twice.
    """
    now = now or owner_now()
    due_now = as_utc(now)
    fired: list[dict] = []
    for row in memory.commitment_list("open"):
        if not row["due_at"]:
            continue
        due = as_utc(datetime.fromisoformat(row["due_at"]))
        if due > due_now:
            continue
        fired.append(row)
        if row["recurrence"]:
            nxt = next_due(Schedule(due, row["recurrence"]), now)
            if nxt:
                memory.commitment_reschedule(row["id"], utc_iso(nxt))
            else:
                memory.commitment_complete(row["id"])
        else:
            memory.commitment_complete(row["id"])
    return fired
