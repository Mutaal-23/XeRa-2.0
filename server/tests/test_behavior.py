
from fastapi.testclient import TestClient

from hera.behavior import BehaviorDirector
from hera.events import EventType
from hera.main import app


def _types(decisions) -> list[str]:
    return [decision.event_type.value for decision in decisions]


def test_turn_and_speaking_priority() -> None:
    director = BehaviorDirector(clock=lambda: 10.0)
    decisions = director.observe("s", "hera", EventType.TURN_STARTED)
    assert director.snapshot("s")["state"] == "thinking"
    assert _types(decisions) == ["avatar.state"]

    decisions = director.fact("s", "hera", "listening", now=10.0)
    assert director.snapshot("s")["state"] == "thinking"
    assert decisions == []

    director.fact("s", "hera", "speech_started", now=10.0)
    assert director.snapshot("s")["state"] == "speaking"
    director.observe("s", "hera", EventType.TURN_ENDED, now=10.0)
    assert director.snapshot("s")["state"] == "speaking"
    director.fact("s", "hera", "speech_ended", now=10.0)
    assert director.snapshot("s")["state"] == "listening"


def test_touch_has_cooldown_and_emits_emotion_and_pose() -> None:
    director = BehaviorDirector(clock=lambda: 20.0)
    first = director.touch("s", "hera", "head", now=20.0)
    assert _types(first) == ["touch.detected", "emotion.changed", "gesture.requested"]
    assert director.snapshot("s")["emotion"] == "happy"
    assert director.touch("s", "hera", "head", now=20.5) == []
    assert director.touch("s", "hera", "head", now=21.3)


def test_explicit_emotion_wins_over_automatic_affect() -> None:
    director = BehaviorDirector(clock=lambda: 30.0)
    director.observe(
        "s", "hera", EventType.EMOTION_CHANGED,
        {"emotion": "relaxed", "source": "explicit"}, now=30.0,
    )
    decisions = director.observe(
        "s", "hera", EventType.EMOTION_CHANGED,
        {"emotion": "happy", "source": "affect"}, now=31.0,
    )
    assert director.snapshot("s")["emotion"] == "relaxed"
    assert any(
        decision.event_type is EventType.EMOTION_CHANGED
        and decision.payload["emotion"] == "relaxed"
        for decision in decisions
    )


def test_idle_gesture_respects_cooldown() -> None:
    director = BehaviorDirector(clock=lambda: 40.0, auto_gesture_cooldown=15.0)
    director.observe(
        "s", "hera", EventType.EMOTION_CHANGED,
        {"emotion": "happy", "source": "affect"}, now=40.0,
    )
    first = director.observe("s", "hera", EventType.TURN_ENDED, now=40.0)
    assert "gesture.requested" in _types(first)
    second = director.observe("s", "hera", EventType.TURN_ENDED, now=41.0)
    assert "gesture.requested" not in _types(second)


def test_behavior_fact_endpoint_publishes_state() -> None:
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    response = client.post(
        f"/api/v1/sessions/{session_id}/behavior",
        json={"fact": "listening", "agent": "hera"},
    )
    assert response.status_code == 200
    assert response.json()["state"] == "listening"
    assert client.get(f"/api/v1/sessions/{session_id}/behavior").json()["state"] == "listening"
    client.delete(f"/api/v1/sessions/{session_id}")
