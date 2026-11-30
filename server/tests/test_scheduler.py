import asyncio
from datetime import datetime

import pytest

from hera.scheduler import Scheduler


class FakeBus:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    async def broadcast(self, event_type, payload) -> int:
        self.events.append((event_type, payload))
        return 1


class FakeProvider:
    model = "fake"

    def complete(self, messages, *, reasoning_effort=None):
        from hera.llm import Completion

        return Completion(model="fake", content="[]")


def test_should_run_nightly_only_after_hour_and_once_per_day() -> None:
    s = Scheduler(nightly_hour=3)
    assert s._should_run_nightly(datetime(2026, 11, 23, 2, 59)) is False
    assert s._should_run_nightly(datetime(2026, 11, 23, 3, 0)) is True

    s._last_nightly_date = datetime(2026, 11, 23).date()
    assert s._should_run_nightly(datetime(2026, 11, 23, 4, 0)) is False
    assert s._should_run_nightly(datetime(2026, 11, 24, 4, 0)) is True


def test_check_reminders_fires_and_broadcasts() -> None:
    import asyncio

    from hera.memory import MemoryStore

    m = MemoryStore(":memory:")
    past = datetime(2026, 11, 23, 10, 0, 0).isoformat(timespec="seconds")
    m.commitment_add("call mom", past, None)

    fake = FakeBus()
    s = Scheduler()
    count = asyncio.run(s.check_reminders(memory=m, _bus=fake))

    assert count == 1
    assert fake.events[0][0].value == "reminder.due"
    assert fake.events[0][1]["text"] == "call mom"


def test_run_nightly_broadcasts_result() -> None:
    import asyncio

    from hera.memory import MemoryStore

    m = MemoryStore(":memory:")
    m.journal_add("user: my name is Mutaal\nhera: noted")

    fake = FakeBus()
    s = Scheduler()
    written = asyncio.run(s.run_nightly(memory=m, provider=FakeProvider(), _bus=fake))

    assert written == 0  # fake provider returns no facts
    assert fake.events[0][0].value == "nightly.extracted"
    assert fake.events[0][1] == {"scanned": 1, "written": 0}


def test_compact_journal_applies_configured_retention() -> None:
    import asyncio

    class FakeMemory:
        def __init__(self) -> None:
            self.kwargs = None

        def journal_compact(self, **kwargs):
            self.kwargs = kwargs
            return {"deleted": 2}

    memory = FakeMemory()
    result = asyncio.run(Scheduler().compact_journal(memory=memory))
    assert result == {"deleted": 2}
    assert memory.kwargs == {"keep_days": 30, "dry_run": False}


def test_index_documents_backfills_chunk_vectors(monkeypatch) -> None:
    from hera.memory import MemoryStore

    class FakeEmbedder:
        model = "fake-doc"

        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

    memory = MemoryStore(":memory:")
    memory.document_create("notes.txt", ["green dress notes"], agent="hera")
    monkeypatch.setattr("hera.embeddings.from_settings", lambda: FakeEmbedder())

    assert asyncio.run(Scheduler().index_documents(memory=memory)) == 1
    assert memory.document_embedding_count("fake-doc") == 1


def test_index_documents_is_a_noop_without_an_embedder(monkeypatch) -> None:
    monkeypatch.setattr("hera.embeddings.from_settings", lambda: None)
    assert asyncio.run(Scheduler().index_documents(memory=object())) == 0


@pytest.mark.parametrize("interval", [0, -5])
def test_non_positive_interval_disables_loop(interval: int) -> None:
    scheduler = Scheduler(interval=interval)
    # Returns immediately instead of spinning or sleeping on a bad interval.
    asyncio.run(asyncio.wait_for(scheduler.loop(), timeout=1.0))


def test_slow_maintenance_does_not_delay_reminders(monkeypatch) -> None:
    scheduler = Scheduler(interval=0.01, nightly_hour=0)
    calls: list[str] = []

    async def slow_maintenance() -> None:
        await asyncio.sleep(0.5)
        calls.append("maintenance")

    async def reminders(*args, **kwargs) -> int:
        calls.append("reminder")
        if calls.count("reminder") >= 3:
            raise asyncio.CancelledError
        return 0

    async def no_index(*args, **kwargs) -> int:
        return 0

    monkeypatch.setattr(scheduler, "_run_maintenance", slow_maintenance)
    monkeypatch.setattr(scheduler, "check_reminders", reminders)
    monkeypatch.setattr(scheduler, "index_embeddings", no_index)
    monkeypatch.setattr(scheduler, "index_documents", no_index)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())

    # Reminders keep firing while the slow nightly work is still running.
    assert calls.count("reminder") >= 3
    assert "maintenance" not in calls
