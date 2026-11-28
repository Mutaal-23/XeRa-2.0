import asyncio
import threading

from fastapi.testclient import TestClient

from hera.api.turns import _ACTIVE_TURNS, cancel_turn
from hera.main import app
from hera.memory import MemoryStore
from hera.orchestration import build_plan, run_turn
from hera.persona import load_persona


def test_cancel_endpoint_sets_active_turn_event() -> None:
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    event = threading.Event()
    _ACTIVE_TURNS["turn_cancel"] = (session_id, "hera", event)
    try:
        result = asyncio.run(cancel_turn("turn_cancel"))
        assert result == {"turn_id": "turn_cancel", "cancelled": True}
        assert event.is_set()
    finally:
        _ACTIVE_TURNS.pop("turn_cancel", None)
        client.delete(f"/api/v1/sessions/{session_id}")


def test_run_turn_stops_emitting_and_records_partial_as_not_ok() -> None:
    memory = MemoryStore(":memory:")
    cancel_event = threading.Event()
    emitted = []

    async def emit(event_type, payload):
        emitted.append((event_type, payload))
        if event_type == "turn.token":
            cancel_event.set()

    async def deltas():
        yield "partial"
        yield "late"

    plan = build_plan(question="hello", persona=load_persona(), memory=memory)
    answer = asyncio.run(
        run_turn(
            plan=plan,
            make_deltas=lambda messages: deltas(),
            memory=memory,
            emit=emit,
            question="hello",
            model="fake",
            session_id="ses_cancel",
            cancel_event=cancel_event,
        )
    )
    assert answer == "partial"
    assert [payload["text"] for event_type, payload in emitted if event_type == "turn.token"] == ["partial"]
    assert memory.conn.execute("SELECT ok FROM outbound").fetchone()[0] == 0
    assert memory.recent_messages("ses_cancel", agent="hera")[-1] == ("assistant", "partial")
