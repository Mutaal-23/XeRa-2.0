import asyncio

import pytest
from fastapi.testclient import TestClient

from hera.events import EventBus, EventType, UnknownSession
from hera.main import app
from hera.settings import settings

client = TestClient(app)


def _bus_with_session() -> EventBus:
    bus = EventBus()
    bus.open_session("ses_test")
    return bus


def test_sequence_is_monotonic_per_session() -> None:
    bus = _bus_with_session()
    first = asyncio.run(bus.publish(EventType.AVATAR_STATE, "ses_test", {"state": "idle"}))
    second = asyncio.run(bus.publish(EventType.AVATAR_STATE, "ses_test", {"state": "listening"}))
    assert second.seq == first.seq + 1


def test_turn_events_require_turn_id() -> None:
    bus = _bus_with_session()
    with pytest.raises(ValueError):
        asyncio.run(bus.publish(EventType.TURN_TOKEN, "ses_test", {"text": "hi"}))
    with pytest.raises(ValueError):
        asyncio.run(
            bus.publish(
                EventType.TURN_STATUS,
                "ses_test",
                {"stage": "thinking", "label": "Thinking…"},
            )
        )


def test_unknown_session_is_refused() -> None:
    bus = EventBus()
    with pytest.raises(UnknownSession):
        asyncio.run(bus.publish(EventType.AVATAR_STATE, "ses_missing", {}))


def test_subscriber_receives_published_events() -> None:
    bus = _bus_with_session()
    queue = bus.subscribe("ses_test")

    async def scenario() -> list[str]:
        await bus.publish(EventType.TURN_STARTED, "ses_test", turn_id="t1")
        await bus.publish(EventType.TURN_TOKEN, "ses_test", {"text": "Hello"}, turn_id="t1")
        await bus.publish(EventType.TURN_ENDED, "ses_test", turn_id="t1")
        return [queue.get_nowait().type.value for _ in range(3)]

    assert asyncio.run(scenario()) == [
        "turn.started",
        "turn.token",
        "turn.ended",
    ]


def test_publish_endpoint_assigns_sequence() -> None:
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]

    response = client.post(
        f"/api/v1/sessions/{session_id}/events",
        json={"type": "emotion.changed", "payload": {"emotion": "curious", "intensity": 0.6}},
    )
    assert response.status_code == 202
    assert response.json()["seq"] == 2  # session.started was seq 1

    client.delete(f"/api/v1/sessions/{session_id}")


def test_publish_rejects_turn_event_without_turn_id() -> None:
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    response = client.post(
        f"/api/v1/sessions/{session_id}/events",
        json={"type": "turn.token", "payload": {"text": "x"}},
    )
    assert response.status_code == 422
    client.delete(f"/api/v1/sessions/{session_id}")


def test_replay_is_bounded_and_resumes_after_last_event_id(monkeypatch) -> None:
    monkeypatch.setattr(settings, "event_history_size", 3)
    bus = _bus_with_session()

    async def scenario() -> None:
        for index in range(5):
            await bus.publish(EventType.AVATAR_STATE, "ses_test", {"index": index})

    asyncio.run(scenario())
    assert [event.seq for event in bus.replay("ses_test", 1)] == [3, 4, 5]
    assert [event.seq for event in bus.replay("ses_test", 5)] == []


def test_close_emits_one_terminal_event_and_reopen_clears_old_replay() -> None:
    bus = _bus_with_session()
    first = asyncio.run(bus.publish(EventType.AVATAR_STATE, "ses_test", {}))
    queue = bus.subscribe("ses_test")
    bus.close_session("ses_test")
    ended = queue.get_nowait()
    assert ended.type == EventType.SESSION_ENDED
    assert ended.seq == first.seq + 1
    assert queue.empty()

    bus.open_session("ses_test", reset_history=True)
    assert bus.replay("ses_test", first.seq) == []
    next_event = asyncio.run(bus.publish(EventType.AVATAR_STATE, "ses_test", {}))
    assert next_event.seq == ended.seq + 1


def test_slow_subscriber_drops_oldest_event_without_blocking_producer() -> None:
    bus = _bus_with_session()
    queue = bus.subscribe("ses_test", maxsize=2)

    async def scenario() -> None:
        for index in range(3):
            await bus.publish(EventType.AVATAR_STATE, "ses_test", {"index": index})

    asyncio.run(scenario())
    assert [queue.get_nowait().seq, queue.get_nowait().seq] == [2, 3]
    assert queue.empty()
