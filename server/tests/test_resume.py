"""Approving a self-edit in chat runs the tool and resumes the turn."""

import json

from fastapi.testclient import TestClient

from hera.events import EventType, bus
from hera.main import app
from hera.memory import MemoryStore
from hera.tools import Tool, register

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
    approval = memory.approval_request("test.change", "{}", ttl_seconds=300)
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
                "args": {"path": "README.md"},
            }
        ),
    )

    response = client.post(f"/api/v1/approvals/{approval}/resume")
    assert response.status_code == 200
    assert "turn.cleared" in response.text
    assert "tool.ran" in response.text
    assert "Done." in response.text
    assert memory.meta_get(f"pending_turn:{approval}") is None


def test_resume_requires_approval(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    approval = memory.approval_request("test.change", "{}", ttl_seconds=300)
    response = client.post(f"/api/v1/approvals/{approval}/resume")
    assert response.status_code == 409
