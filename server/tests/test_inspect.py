import json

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
    memory.meta_set(
        f"pending_turn:{approval_id}",
        json.dumps({"session_id": "ses_approval", "agent": "hera"}),
    )

    listed = client.get("/api/v1/approvals").json()["approvals"]
    assert [row["id"] for row in listed] == [approval_id]
    assert listed[0]["session_id"] == "ses_approval"
    assert listed[0]["agent"] == "hera"

    resolved = client.post(
        f"/api/v1/approvals/{approval_id}/resolve", json={"decision": "approve"}
    )
    assert resolved.json()["status"] == "approved"
    assert client.get("/api/v1/approvals").json()["approvals"] == []


def test_memory_fact_correction_retires_the_old_value(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    entity = memory.add_entity("user", "person")
    old = memory.add_fact(entity, "drink", "tea")

    response = client.post(
        f"/api/v1/memory/facts/{old}/correct", json={"value": "coffee"}
    )
    assert response.status_code == 200
    facts = client.get("/api/v1/memory/profile").json()["facts"]
    assert [(f["attribute"], f["value"]) for f in facts] == [("drink", "coffee")]
    assert facts[0]["id"] != old


def test_memory_fact_correction_unknown_is_404(monkeypatch) -> None:
    _memory(monkeypatch)
    assert client.post(
        "/api/v1/memory/facts/999/correct", json={"value": "x"}
    ).status_code == 404


def test_memory_export_includes_facts_and_history(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    entity = memory.ensure_entity("user")
    memory.add_fact(entity, "city", "Lahore")
    memory.journal_add("user: I live in Lahore")
    memory.message_add("s1", "user", "user", "hello")

    response = client.get("/api/v1/memory/export?include_chats=true")
    assert response.status_code == 200
    body = response.json()
    assert [fact["value"] for fact in body["facts"]] == ["Lahore"]
    assert body["journal"][0]["entry"] == "user: I live in Lahore"
    assert body["chats"][0]["messages"][0]["content"] == "hello"
    assert body["exported_at"]

    bounded = client.get("/api/v1/memory/export?journal_limit=1").json()
    assert len(bounded["journal"]) == 1
    assert "chats" not in bounded


def test_forget_fact_endpoint_deletes_and_audits(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    entity = memory.ensure_entity("user")
    fact_id = memory.add_fact(entity, "city", "Lahore")

    response = client.delete(f"/api/v1/memory/facts/{fact_id}")
    assert response.status_code == 200
    assert response.json() == {"id": fact_id, "deleted": True}
    assert client.get("/api/v1/memory/profile").json()["facts"] == []
    assert client.delete(f"/api/v1/memory/facts/{fact_id}").status_code == 404

    row = memory.conn.execute(
        "SELECT action FROM audit ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["action"] == "memory.forget_fact"
    assert memory.verify_audit_chain() is True


def test_forget_journal_endpoint(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    journal_id = memory.journal_add("a private note")

    assert client.delete(f"/api/v1/memory/journal/{journal_id}").status_code == 200
    assert client.get("/api/v1/memory/journal").json()["entries"] == []
    assert client.delete(f"/api/v1/memory/journal/{journal_id}").status_code == 404
    row = memory.conn.execute(
        "SELECT action FROM audit ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["action"] == "memory.forget_journal"


def test_forget_chat_and_message_endpoints(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    first = memory.message_add("s1", "user", "user", "hello")
    memory.message_add("s1", "hera", "assistant", "hi")

    assert client.delete(f"/api/v1/memory/messages/{first}").status_code == 200
    assert client.delete(f"/api/v1/memory/messages/{first}").status_code == 404

    assert client.delete("/api/v1/memory/chats/s1").json() == {
        "session_id": "s1",
        "deleted": 1,
    }
    assert client.delete("/api/v1/memory/chats/s1").status_code == 404
    actions = [
        row["action"]
        for row in memory.conn.execute("SELECT action FROM audit ORDER BY id").fetchall()
    ]
    assert actions == ["memory.forget_message", "memory.forget_chat"]
    assert memory.verify_audit_chain() is True


def test_compact_journal_endpoint_dry_run_then_apply(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    memory.meta_set("extract_cursor", "999")
    removable = memory.journal_add("old chatter")
    durable = memory.journal_add("explicit memory: keep me", importance=1.0)
    memory.conn.execute("UPDATE journal SET created_at = datetime('now', '-400 days')")
    memory.conn.commit()

    preview = client.post(
        "/api/v1/memory/journal/compact", json={"keep_days": 30, "keep_recent": 0}
    )
    assert preview.status_code == 200
    assert preview.json()["dry_run"] is True
    assert preview.json()["deleted"] == 0
    assert memory.conn.execute("SELECT COUNT(*) AS n FROM journal").fetchone()["n"] == 2

    applied = client.post(
        "/api/v1/memory/journal/compact",
        json={"keep_days": 30, "keep_recent": 0, "dry_run": False},
    )
    assert applied.json()["deleted"] == 1
    remaining = {row["id"] for row in memory.conn.execute("SELECT id FROM journal")}
    assert remaining == {durable}
    assert removable not in remaining

    row = memory.conn.execute(
        "SELECT action FROM audit ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["action"] == "memory.compact_journal"


def test_compact_journal_defaults_to_a_dry_run(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    memory.meta_set("extract_cursor", "999")
    memory.journal_add("old chatter")
    memory.conn.execute("UPDATE journal SET created_at = datetime('now', '-400 days')")
    memory.conn.commit()

    response = client.post("/api/v1/memory/journal/compact")
    assert response.status_code == 200
    assert response.json()["dry_run"] is True
    assert memory.conn.execute("SELECT COUNT(*) AS n FROM journal").fetchone()["n"] == 1


def test_correct_fact_rejects_whitespace_only(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    entity = memory.ensure_entity("user")
    fact_id = memory.add_fact(entity, "city", "Lahore")
    response = client.post(
        f"/api/v1/memory/facts/{fact_id}/correct", json={"value": "   "}
    )
    assert response.status_code == 422
    assert [fact.value for fact in memory.current_facts(entity)] == ["Lahore"]
