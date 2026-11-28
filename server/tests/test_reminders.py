from datetime import UTC, datetime, timedelta

from hera.reminders import next_due, parse_schedule

NOW = datetime(2026, 11, 23, 10, 0, 0)  # Monday


def test_in_relative() -> None:
    s = parse_schedule("remind me in 10 minutes", NOW)
    assert s.due_at == NOW + timedelta(minutes=10)
    assert s.recurrence is None

    s = parse_schedule("in 2 hours", NOW)
    assert s.due_at == NOW + timedelta(hours=2)
    assert s.recurrence is None

    s = parse_schedule("in 3 days", NOW)
    assert s.due_at == NOW + timedelta(days=3)


def test_at_time() -> None:
    s = parse_schedule("remind me at 5pm", NOW)
    assert s.due_at == datetime(2026, 11, 23, 17, 0, 0)

    s = parse_schedule("at 17:30", NOW)
    assert s.due_at == datetime(2026, 11, 23, 17, 30, 0)


def test_tomorrow() -> None:
    s = parse_schedule("tomorrow at 9am", NOW)
    assert s.due_at == datetime(2026, 11, 24, 9, 0, 0)


def test_every_interval_recurring() -> None:
    s = parse_schedule("every 2 hours", NOW)
    assert s.recurrence == "hourly:2"
    assert next_due(s, NOW) == NOW + timedelta(hours=2)


def test_every_day_recurring() -> None:
    s = parse_schedule("every day at 8am", NOW)
    assert s.recurrence == "daily:08:00"
    assert next_due(s, NOW) == datetime(2026, 11, 24, 8, 0, 0)


def test_every_weekday_recurring() -> None:
    s = parse_schedule("every weekday at 9", NOW)
    assert s.recurrence == "weekdays:09:00"
    # Monday 10:00 -> next weekday 9:00 is Tuesday.
    assert next_due(s, NOW) == datetime(2026, 11, 24, 9, 0, 0)


def test_undated_commitment() -> None:
    s = parse_schedule("remember to call mom", NOW)
    assert s.due_at is None
    assert s.recurrence is None
    assert next_due(s, NOW) is None


def test_weekend_skipped_for_weekdays() -> None:
    # Saturday 10:00 -> next weekday is Monday.
    saturday = datetime(2026, 11, 21, 10, 0, 0)
    s = parse_schedule("every weekday at 9", saturday)
    assert next_due(s, saturday) == datetime(2026, 11, 23, 9, 0, 0)


def test_fire_due_marks_one_off_done() -> None:
    from hera.memory import MemoryStore
    from hera.reminders import fire_due

    m = MemoryStore(":memory:")
    m.commitment_add("call mom", NOW.isoformat(timespec="seconds"), None)

    fired = fire_due(m, NOW + timedelta(minutes=1))
    assert [r["text"] for r in fired] == ["call mom"]
    assert m.commitment_list("open") == []


def test_fire_due_rolls_recurring_forward() -> None:
    from hera.memory import MemoryStore
    from hera.reminders import fire_due

    m = MemoryStore(":memory:")
    m.commitment_add("stand up", NOW.isoformat(timespec="seconds"), "hourly:2")

    fired = fire_due(m, NOW + timedelta(minutes=5))
    assert [r["text"] for r in fired] == ["stand up"]
    # Still open, rescheduled to the next occurrence.
    rows = m.commitment_list("open")
    assert len(rows) == 1
    assert rows[0]["recurrence"] == "hourly:2"


def test_fire_due_compares_utc_instants_on_owner_local_clock() -> None:
    from zoneinfo import ZoneInfo

    from hera.memory import MemoryStore
    from hera.reminders import fire_due

    karachi = ZoneInfo("Asia/Karachi")
    due_utc = datetime(2026, 11, 23, 4, 0, tzinfo=UTC)
    before = datetime(2026, 11, 23, 8, 59, tzinfo=karachi)
    at_due = datetime(2026, 11, 23, 9, 0, tzinfo=karachi)
    m = MemoryStore(":memory:")
    m.commitment_add("call mom", due_utc.isoformat(), None)

    assert fire_due(m, before) == []
    assert [r["text"] for r in fire_due(m, at_due)] == ["call mom"]


def test_daily_recurrence_reschedules_in_owner_timezone() -> None:
    from zoneinfo import ZoneInfo

    from hera.memory import MemoryStore
    from hera.reminders import fire_due

    karachi = ZoneInfo("Asia/Karachi")
    due_utc = datetime(2026, 11, 23, 4, 0, tzinfo=UTC)
    now = datetime(2026, 11, 23, 9, 5, tzinfo=karachi)
    m = MemoryStore(":memory:")
    m.commitment_add("stand up", due_utc.isoformat(), "daily:09:00")

    fire_due(m, now)

    assert m.commitment_list("open")[0]["due_at"] == "2026-11-24T04:00:00+00:00"
