"""Approving a self-edit in chat runs the tool and resumes the turn."""

import json

from fastapi.testclient import TestClient

from hera.events import bus
from hera.main import app
from hera.memory import MemoryStore
from hera.tools import Tool, _approval_subject, register, run_tool

client = TestClient(app)


class FakeProvider:
    model = "fake"

    async def astream(self, messages, **kwargs):
        yield "Done."


def test_approved_tool_resumes_and_streams(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    monkeypatch.setattr("hera.api.tools.build_lane", lambda name: FakeProvider())

    async def change(args):
        return {"path": args["path"], "replaced": 1}

    register(
        Tool(
            "test.change",
            "test",
            frozenset({"change"}),
            requires_approval=True,
            run=change,
        )
    )

    session_id = "ses_resume"
    bus.open_session(session_id)
    args = {"path": "README.md"}
    approval = memory.approval_request("test.change", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")
    memory.meta_set(
        f"pending_turn:{approval}",
        json.dumps(
            {
                "session_id": session_id,
                "turn_id": "turn_resume",
                "question": "change it",
                "agent": "hera",
                "lane": "hera",
                "model": "fake",
                "messages": [
                    {"role": "system", "content": "test"},
                    {"role": "user", "content": "change it"},
                ],
                "tool": "test.change",
                "args": args,
            }
        ),
    )

    response = client.post(f"/api/v1/approvals/{approval}/resume")
    assert response.status_code == 200
    assert "turn.cleared" in response.text
    assert "tool.ran" in response.text
    assert "Done." in response.text
    assert memory.meta_get(f"pending_turn:{approval}") is None


def test_approval_is_bound_to_arguments_and_consumed_once() -> None:
    import asyncio

    calls = 0

    async def change(args):
        nonlocal calls
        await asyncio.sleep(0)
        calls += 1
        return {"path": args["path"]}

    register(
        Tool(
            "test.once",
            "test",
            frozenset({"change"}),
            requires_approval=True,
            run=change,
        )
    )
    memory = MemoryStore(":memory:")
    args = {"path": "README.md"}
    approval = memory.approval_request("test.once", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")

    mismatch = asyncio.run(
        run_tool("test.once", {"path": "OTHER.md"}, memory, approval_id=approval)
    )
    assert mismatch["status"] == "denied"
    assert calls == 0

    async def replay_twice():
        return await asyncio.gather(
            run_tool("test.once", args, memory, approval_id=approval),
            run_tool("test.once", args, memory, approval_id=approval),
        )

    results = asyncio.run(replay_twice())
    assert sorted(result["status"] for result in results) == ["consumed", "ok"]
    assert calls == 1


def test_resumed_turn_is_registered_for_cancellation(monkeypatch) -> None:
    import asyncio

    from hera.api.tools import resume_approval_endpoint
    from hera.api.turns import _ACTIVE_TURNS, cancel_turn

    async def change(args):
        return {"path": args["path"]}

    register(
        Tool(
            "test.cancel",
            "test",
            frozenset({"change"}),
            requires_approval=True,
            run=change,
        )
    )

    class WaitingProvider:
        model = "fake"

        async def astream(self, messages, *, cancel_event=None):
            while cancel_event is not None and not cancel_event.is_set():
                await asyncio.sleep(0.01)
            if False:
                yield ""

    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    monkeypatch.setattr("hera.api.tools.build_lane", lambda name: WaitingProvider())
    session_id = "ses_resume_cancel"
    bus.open_session(session_id)
    args = {"path": "README.md"}
    approval = memory.approval_request("test.cancel", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")
    memory.meta_set(
        f"pending_turn:{approval}",
        json.dumps(
            {
                "session_id": session_id,
                "turn_id": "turn_resume_cancel",
                "question": "change it",
                "agent": "hera",
                "lane": "hera",
                "model": "fake",
                "messages": [{"role": "user", "content": "change it"}],
                "tool": "test.cancel",
                "args": args,
            }
        ),
    )

    async def scenario() -> None:
        response = await resume_approval_endpoint(approval)
        iterator = response.body_iterator.__aiter__()
        first = await iterator.__anext__()
        assert "turn.started" in first
        assert "turn_resume_cancel" in _ACTIVE_TURNS
        await cancel_turn("turn_resume_cancel")
        remainder = "".join([chunk async for chunk in iterator])
        assert "turn.ended" in remainder
        assert '"cancelled":true' in remainder
        assert "turn_resume_cancel" not in _ACTIVE_TURNS

    try:
        asyncio.run(scenario())
    finally:
        _ACTIVE_TURNS.pop("turn_resume_cancel", None)
        bus.close_session(session_id)


def test_direct_resume_respects_turn_rate_limit(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    monkeypatch.setattr("hera.api.tools.turn_limiter.allow", lambda *args: False)
    session_id = "ses_resume_limited"
    bus.open_session(session_id)
    args = {"path": "README.md"}
    approval = memory.approval_request("test.change", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")
    memory.meta_set(
        f"pending_turn:{approval}",
        json.dumps(
            {
                "session_id": session_id,
                "turn_id": "turn_resume_limited",
                "question": "change it",
                "agent": "hera",
                "lane": "hera",
                "model": "fake",
                "messages": [{"role": "user", "content": "change it"}],
                "tool": "test.change",
                "args": args,
            }
        ),
    )
    try:
        response = client.post(f"/api/v1/approvals/{approval}/resume")
        assert response.status_code == 429
    finally:
        bus.close_session(session_id)


def test_resume_requires_approval(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    approval = memory.approval_request("test.change", "{}", ttl_seconds=300)
    response = client.post(f"/api/v1/approvals/{approval}/resume")
    assert response.status_code == 409
