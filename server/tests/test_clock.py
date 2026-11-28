from datetime import UTC, datetime, timedelta

from hera import clock
from hera.settings import settings


def test_owner_clock_uses_configured_timezone(monkeypatch) -> None:
    monkeypatch.setattr(settings, "timezone", "Asia/Karachi")
    current = clock.now()
    assert current.utcoffset() == timedelta(hours=5)
    assert clock.prompt_context().startswith("Current owner-local time:")
    assert "Asia/Karachi" in clock.prompt_context()


def test_legacy_naive_instants_are_treated_as_utc() -> None:
    naive = datetime(2026, 11, 28, 12, 0)
    assert clock.as_utc(naive) == datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def test_aware_instants_are_normalized_to_utc() -> None:
    karachi = clock.ZoneInfo("Asia/Karachi")
    local = datetime(2026, 11, 28, 17, 0, tzinfo=karachi)
    assert clock.utc_iso(local) == "2026-11-28T12:00:00+00:00"
