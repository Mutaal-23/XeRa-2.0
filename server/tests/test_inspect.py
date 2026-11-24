from fastapi.testclient import TestClient

from hera.main import app
from hera.memory import MemoryStore

client = TestClient(app)


def _memory(monkeypatch) -> MemoryStore:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.inspect.get_memory", lambda: memory)
    return memory


def test_agents_roster() -> None:
    response = client.get("/api/v1/agents")
    assert response.status_code == 200
    names = {agent["name"] for agent in response.json()["agents"]}
    assert {"Hera", "Xeno", "Forge", "Sage", "Lens"} <= names


def test_memory_profile_and_journal(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    entity = memory.ensure_entity("user")
    memory.add_fact(entity, "likes", "dark roast coffee")
    memory.journal_add("user: hello")

    profile = client.get("/api/v1/memory/profile").json()
    assert any(fact["value"] == "dark roast coffee" for fact in profile["facts"])

    journal = client.get("/api/v1/memory/journal?limit=5").json()
    assert journal["entries"][0]["entry"] == "user: hello"


def test_approvals_list_and_resolve(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: memory)
    approval_id = memory.approval_request("camera.capture", "{}")

    listed = client.get("/api/v1/approvals").json()["approvals"]
    assert [row["id"] for row in listed] == [approval_id]

    resolved = client.post(
        f"/api/v1/approvals/{approval_id}/resolve", json={"decision": "approve"}
    )
    assert resolved.json()["status"] == "approved"
    assert client.get("/api/v1/approvals").json()["approvals"] == []
