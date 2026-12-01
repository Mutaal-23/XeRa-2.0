"""Two-mind turn routing.

Exercises ``_run`` with fake lanes: no network, no keys. Verifies the consult
path (brain brief -> voice render) and the voice-only path, plus bookkeeping.
"""

import asyncio
import json

from fastapi.testclient import TestClient

from hera.api.turns import TurnRequest, _is_approval, _pending_approval_for_session, _run
from hera.llm import Completion
from hera.main import app
from hera.memory import MemoryStore
from hera.persona import Mode, load_persona


class FakeLane:
    def __init__(self, model: str, brief: str = "FACT: 42") -> None:
        self.model = model
        self.brief = brief
        self.complete_calls: list[list] = []
        self.streamed: list[str] = []
        self.messages: list[list] = []

    def complete(self, messages, *, reasoning_effort=None, max_tokens=None) -> Completion:
        self.complete_calls.append(messages)
        return Completion(model=self.model, content=self.brief)

    async def astream(self, messages, *, reasoning_effort=None, cancel_event=None):
        self.messages.append(messages)
        for chunk in ("Hello", " world"):
            self.streamed.append(chunk)
            yield chunk


def _memory_with_user() -> MemoryStore:
    m = MemoryStore(":memory:")
    eid = m.add_entity("person:mutaal")
    m.add_alias(eid, "user")
    return m


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def publish(self, event_type, payload: dict) -> None:
        val = event_type.value if hasattr(event_type, "value") else event_type
        self.events.append((val, payload))


def _run_turn(body, mode, reasoning, monkeypatch, brain, voice):
    rec = Recorder()

    def fake_ready(agent):
        return brain if agent == "hera-brain" else voice

    monkeypatch.setattr("hera.api.turns._lane_ready", fake_ready)
    m = _memory_with_user()
    persona = load_persona()
    asyncio.run(_run(body, mode, reasoning, m, persona, "turn_1", rec.publish))
    return m, rec


def test_consult_path_brain_then_voice(monkeypatch) -> None:
    brain = FakeLane("deepseek-v4.1-flash")
    voice = FakeLane("Cydonia-24B")
    body = TurnRequest(session_id="ses_x", text="why is my code failing", agent="hera")

    m, rec = _run_turn(body, Mode.NORMAL, "high", monkeypatch, brain, voice)

    # Brain reasoned, voice rendered.
    assert len(brain.complete_calls) == 1
    assert voice.streamed == ["Hello", " world"]

    stages = [p for t, p in rec.events if t == "turn.stage"]
    assert stages == [
        {"stage": "thinking", "model": "deepseek-v4.1-flash"},
        {"stage": "speaking", "model": "Cydonia-24B"},
    ]

    # Only the spoken answer is persisted, exactly once.
    assert m.recent_messages("ses_x", agent="hera") == [
        ("user", "why is my code failing"),
        ("assistant", "Hello world"),
    ]

    # The brief is never journalled (journal feeds nightly extraction).
    rows = m.conn.execute("SELECT entry FROM journal").fetchall()
    assert not any("FACT: 42" in r["entry"] for r in rows)

    # The brief is in the ledger under the brain lane.
    lanes = [r["lane"] for r in m.conn.execute("SELECT lane FROM outbound").fetchall()]
    assert "hera-brain" in lanes
    assert "hera" in lanes
    assert m.verify_audit_chain() is True


def test_work_path_streams_from_the_brain(monkeypatch) -> None:
    """Work answers directly: no brief, no second model before the first token."""
    monkeypatch.setattr("hera.api.turns._opencode_ready", lambda: False)
    brain = FakeLane("deepseek-v4.1-flash")
    voice = FakeLane("Cydonia-24B")
    body = TurnRequest(session_id="ses_w", text="fix my retry loop", agent="hera")

    m, rec = _run_turn(body, Mode.WORK, "low", monkeypatch, brain, voice)

    assert brain.complete_calls == []
    assert brain.streamed == ["Hello", " world"]
    assert voice.streamed == []

    stages = [p for t, p in rec.events if t == "turn.stage"]
    assert stages == [{"stage": "thinking", "model": "deepseek-v4.1-flash"}]
    assert m.recent_messages("ses_w", agent="hera") == [
        ("user", "fix my retry loop"),
        ("assistant", "Hello world"),
    ]


def test_gentle_path_voice_only(monkeypatch) -> None:
    brain = FakeLane("deepseek-v4.1-flash")
    voice = FakeLane("Cydonia-24B")
    body = TurnRequest(session_id="ses_y", text="i had a rough day", agent="hera")

    m, rec = _run_turn(body, Mode.GENTLE, "low", monkeypatch, brain, voice)

    assert brain.complete_calls == []
    assert voice.streamed == ["Hello", " world"]

    stages = [p for t, p in rec.events if t == "turn.stage"]
    assert stages == [{"stage": "speaking", "model": "Cydonia-24B"}]

    # One outbound record (voice), no brain brief.
    lanes = [r["lane"] for r in m.conn.execute("SELECT lane FROM outbound").fetchall()]
    assert lanes == ["hera"]


def test_missing_voice_degrades_to_brain(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.turns._opencode_ready", lambda: False)
    brain = FakeLane("deepseek-v4.1-flash")
    body = TurnRequest(session_id="ses_z", text="why is my code failing", agent="hera")

    rec = Recorder()

    def fake_ready(agent):
        return brain if agent == "hera-brain" else None

    monkeypatch.setattr("hera.api.turns._lane_ready", fake_ready)
    m = _memory_with_user()
    persona = load_persona()
    asyncio.run(_run(body, Mode.WORK, "low", m, persona, "turn_3", rec.publish))

    # Degraded to brain-only; no consult (no voice to render).
    assert len(brain.complete_calls) == 0
    assert brain.streamed == ["Hello", " world"]
    assert m.recent_messages("ses_z", agent="hera")[-1] == ("assistant", "Hello world")


def test_explicit_memory_is_written_before_the_turn(monkeypatch) -> None:
    voice = FakeLane("voice")
    body = TurnRequest(
        session_id="ses_memory",
        text="Remember that my favorite color is green.",
        agent="hera",
    )
    m, _ = _run_turn(body, Mode.NORMAL, "low", monkeypatch, FakeLane("brain"), voice)
    assert [(fact.attribute, fact.value) for fact in m.profile("user")] == [
        ("favorite color", "green")
    ]
    assert "favorite color: green" in voice.messages[0][0].content


def test_new_session_receives_previous_session_context(monkeypatch) -> None:
    voice = FakeLane("voice")
    body = TurnRequest(session_id="ses_current", text="What did I choose?", agent="hera")
    m = _memory_with_user()
    m.message_add("ses_old", "user", "user", "I chose the blue dress yesterday.")
    m.message_add("ses_old", "hera", "assistant", "Noted.")
    monkeypatch.setattr("hera.api.turns._lane_ready", lambda agent: voice)

    asyncio.run(_run(body, Mode.NORMAL, "low", m, load_persona(), "turn_ctx", Recorder().publish))

    system = voice.messages[0][0].content
    assert "Previous conversation context" in system
    assert "blue dress" in system


def test_hybrid_recall_runs_once_and_is_shared_by_brain_and_voice(monkeypatch) -> None:
    brain = FakeLane("brain")
    voice = FakeLane("voice")
    memory = _memory_with_user()
    journal_id = memory.journal_add("We chose the green dress.")
    candidate = memory.fts_candidates("green dress")[0]
    calls = []

    async def fake_recall(memory, text, agent):
        calls.append((text, agent))
        return [candidate]

    monkeypatch.setattr("hera.api.turns._hybrid_recall", fake_recall)
    monkeypatch.setattr("hera.api.turns._lane_ready", lambda agent: brain if agent == "hera-brain" else voice)
    body = TurnRequest(session_id="ses_hybrid", text="what did we choose", agent="hera")
    asyncio.run(_run(body, Mode.NORMAL, "high", memory, load_persona(), "turn_h", Recorder().publish))

    assert calls == [("what did we choose", "hera")]
    assert "green dress" in brain.complete_calls[0][-1].content
    assert "green dress" in voice.messages[0][-1].content
    assert memory.conn.execute(
        "SELECT recall_count FROM journal WHERE id = ?", (journal_id,)
    ).fetchone()[0] == 1


def test_scratch_agent_does_not_run_personal_recall(monkeypatch) -> None:
    async def forbidden(*args, **kwargs):
        raise AssertionError("scratch agent must not recall personal memory")

    monkeypatch.setattr("hera.api.turns._hybrid_recall", forbidden)
    monkeypatch.setattr("hera.api.turns.build_lane", lambda agent: FakeLane("worker"))
    body = TurnRequest(session_id="ses_scratch", text="hello", agent="forge")
    memory = _memory_with_user()
    asyncio.run(_run(body, Mode.NORMAL, "low", memory, load_persona(), "turn_s", Recorder().publish))
    assert memory.conn.execute("SELECT recall_count FROM journal").fetchone()[0] == 0


def test_natural_approval_matches_only_a_real_pending_turn() -> None:
    memory = MemoryStore(":memory:")
    memory.message_add("ses_approval", "user", "user", "generate a selfie")
    memory.message_add("ses_approval", "hera", "assistant", "I need your approval to run avatar.selfie.")
    approval_id = memory.approval_request("avatar.selfie", "outfit=blue")
    memory.meta_set(
        f"pending_turn:{approval_id}",
        '{"session_id":"ses_approval","agent":"hera"}',
    )
    assert _is_approval("approved")
    assert _pending_approval_for_session(memory, "ses_approval", "hera") == approval_id
    assert _pending_approval_for_session(memory, "other", "hera") is None


def test_turn_stream_starts_with_thinking_status(monkeypatch) -> None:
    async def fake_run(*args, **kwargs) -> None:
        return None

    monkeypatch.setattr("hera.api.turns._run", fake_run)
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    events = []
    with client.stream(
        "POST",
        "/api/v1/turns",
        json={"session_id": session_id, "text": "hello", "route": "voice"},
    ) as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
    assert events[0]["type"] == "turn.started"
    assert events[1]["type"] == "avatar.state"
    assert events[2]["type"] == "turn.status"
    assert events[2]["payload"] == {"stage": "thinking", "label": "Thinking…"}


def test_current_user_message_is_not_duplicated_in_model_history(monkeypatch) -> None:
    voice = FakeLane("voice")
    memory = _memory_with_user()
    memory.message_add("ses_history", "user", "user", "earlier question")
    memory.message_add("ses_history", "hera", "assistant", "earlier answer")
    monkeypatch.setattr("hera.api.turns._lane_ready", lambda agent: voice)
    body = TurnRequest(session_id="ses_history", text="current question", agent="hera")

    asyncio.run(_run(body, Mode.NORMAL, "low", memory, load_persona(), "turn_h", Recorder().publish))

    assert sum(message.content == "current question" for message in voice.messages[0]) == 1
    assert memory.recent_messages("ses_history", agent="hera")[-2:] == [
        ("user", "current question"),
        ("assistant", "Hello world"),
    ]


def test_explicit_selfie_forces_voice_tool_route_even_when_brain_requested(monkeypatch) -> None:
    brain = FakeLane("brain")
    voice = FakeLane("voice")
    captured = {}

    async def fake_run_turn(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("hera.api.turns._lane_ready", lambda agent: brain if agent == "hera-brain" else voice)
    monkeypatch.setattr("hera.api.turns.run_turn", fake_run_turn)
    body = TurnRequest(
        session_id="ses_selfie",
        text="pic of urself in a blue hoodie",
        agent="hera",
        route="brain",
    )
    rec = Recorder()
    asyncio.run(_run(body, Mode.NORMAL, "low", _memory_with_user(), load_persona(), "turn_s", rec.publish))

    assert captured["forced_tool_call"] == {
        "tool": "avatar.selfie",
        "args": {"outfit": "a blue hoodie"},
    }
    assert [payload for event, payload in rec.events if event == "turn.stage"] == [
        {"stage": "speaking", "model": "voice"}
    ]
    assert brain.complete_calls == []


def test_turn_stream_emits_terminal_error_and_end(monkeypatch) -> None:
    async def fail(*args, **kwargs):
        raise RuntimeError("provider failed")

    monkeypatch.setattr("hera.api.turns._run", fail)
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    events = []
    with client.stream(
        "POST",
        "/api/v1/turns",
        json={"session_id": session_id, "text": "hello", "route": "voice"},
    ) as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
    assert any(event["type"] == "error" for event in events[:-1])
    assert events[-1]["type"] == "turn.ended"
    assert events[-1]["payload"]["degraded"] is True
    client.delete(f"/api/v1/sessions/{session_id}")


def test_turn_rate_limit_returns_429(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.turns.turn_limiter.allow", lambda *args: False)
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions", json={}).json()["session_id"]
    response = client.post(
        "/api/v1/turns",
        json={"session_id": session_id, "text": "hello", "route": "voice"},
    )
    assert response.status_code == 429
    client.delete(f"/api/v1/sessions/{session_id}")
