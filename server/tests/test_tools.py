import asyncio

from fastapi.testclient import TestClient

from hera.main import app
from hera.memory import MemoryStore
from hera.tools import Tool, get, register, run_tool, set_tool_enabled

client = TestClient(app)


def _fresh_memory(monkeypatch) -> MemoryStore:
    m = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.tools.get_memory", lambda: m)
    return m


def test_tool_public_shape() -> None:
    async def noop(args):
        return {}

    t = Tool("x.y", "desc", frozenset({"read"}), requires_approval=False, run=noop)
    assert t.public() == {
        "name": "x.y",
        "description": "desc",
        "permissions": ["read"],
        "requires_approval": False,
        "reversible": True,
        "enabled": True,
    }


def test_gate_runs_no_approval_tool() -> None:
    async def echo(args):
        return {"got": args["k"]}

    register(Tool("test.echo", "d", frozenset({"read"}), requires_approval=False, run=echo))
    m = MemoryStore(":memory:")
    r = asyncio.run(run_tool("test.echo", {"k": "v"}, m))
    assert r == {"status": "ok", "tool": "test.echo", "got": "v"}


def test_gate_validates_arguments_before_approval() -> None:
    ran = []

    async def action(args):
        ran.append(args)
        return {"done": True}

    register(
        Tool(
            "test.validated",
            "d",
            frozenset({"change"}),
            requires_approval=True,
            args_schema={"required": ["path"], "path": {"type": "string"}},
            run=action,
        )
    )
    memory = MemoryStore(":memory:")
    missing = asyncio.run(run_tool("test.validated", {}, memory))
    wrong = asyncio.run(run_tool("test.validated", {"path": 3}, memory))
    assert missing["status"] == "invalid"
    assert wrong["status"] == "invalid"
    assert ran == []
    assert memory.approvals_pending() == []


def test_disabled_tool_is_blocked_and_audited() -> None:
    ran = []

    async def action(args):
        ran.append(args)
        return {"done": True}

    register(Tool("test.disabled", "d", frozenset({"read"}), requires_approval=False, run=action))
    set_tool_enabled("test.disabled", False)
    memory = MemoryStore(":memory:")
    result = asyncio.run(run_tool("test.disabled", {}, memory))
    assert result["status"] == "disabled"
    assert ran == []
    assert memory.conn.execute(
        "SELECT 1 FROM audit WHERE action = 'tool.disabled'"
    ).fetchone()
    set_tool_enabled("test.disabled", True)


def test_media_tool_result_is_recorded_without_exposing_path() -> None:
    async def image(args):
        return {
            "text": "Generated image: /api/v1/media/abc",
            "media": {
                "id": "abc",
                "url": "/api/v1/media/abc",
                "media_type": "image/png",
                "bytes": 3,
                "path": "/private/server/image.png",
                "agent": "hera",
                "prompt": "portrait",
                "alt": "Hera",
            },
        }

    register(Tool("test.image", "d", frozenset({"network"}), requires_approval=False, run=image))
    memory = MemoryStore(":memory:")
    result = asyncio.run(run_tool("test.image", {}, memory))
    assert "path" not in result["media"]
    assert memory.media_get("abc")["path"] == "/private/server/image.png"


def test_gate_requires_approval_then_runs() -> None:
    ran = []

    async def secret(args):
        ran.append(args)
        return {"done": True}

    register(Tool("test.secret", "d", frozenset({"execute"}), requires_approval=True, run=secret))
    m = MemoryStore(":memory:")

    r1 = asyncio.run(run_tool("test.secret", {"a": 1}, m))
    assert r1["status"] == "pending"
    aid = r1["approval_id"]
    assert ran == []

    # Deny blocks execution.
    m.approval_resolve(aid, "deny")
    r2 = asyncio.run(run_tool("test.secret", {"a": 1}, m, approval_id=aid))
    assert r2["status"] == "denied"
    assert ran == []

    # A fresh approval, then approve, then run.
    r3 = asyncio.run(run_tool("test.secret", {"a": 1}, m))
    m.approval_resolve(r3["approval_id"], "approve")
    r4 = asyncio.run(run_tool("test.secret", {"a": 1}, m, approval_id=r3["approval_id"]))
    assert r4["status"] == "ok"
    assert ran == [{"a": 1}]
    assert m.verify_audit_chain() is True


def test_approval_expires() -> None:
    m = MemoryStore(":memory:")
    aid = m.approval_request("t", "subj", ttl_seconds=-1)
    assert m.approval_status(aid) == "expired"
    assert m.approval_resolve(aid, "approve") == "expired"


def test_unknown_tool_raises() -> None:
    import pytest

    with pytest.raises(KeyError):
        get("nope.nothing")


def test_capture_frame_builds_ffmpeg_command() -> None:
    from hera.camera import capture_frame

    seen: list[list[str]] = []

    def fake(cmd):
        seen.append(cmd)
        return b"PNG"

    assert capture_frame("/dev/video1", runner=fake) == b"PNG"
    assert "/dev/video1" in seen[0]
    assert "-f" in seen[0] and "v4l2" in seen[0]


def test_generate_encodes_prompt() -> None:
    from hera.images import generate

    seen: list[str] = []

    def fake(url):
        seen.append(url)
        return b"IMG"

    assert generate("a cat", fetch=fake) == b"IMG"
    assert "a%20cat" in seen[0]


def test_list_tools_endpoint() -> None:
    r = client.get("/api/v1/tools")
    assert r.status_code == 200
    names = {t["name"] for t in r.json()["tools"]}
    assert {"screen.read", "camera.capture", "image.generate", "avatar.selfie", "system.status", "web.search", "web.fetch"} <= names
    web_tools = {t["name"]: t for t in r.json()["tools"] if t["name"].startswith("web.")}
    assert web_tools["web.search"]["permissions"] == ["network"]
    assert web_tools["web.fetch"]["requires_approval"] is False


def test_system_status_reports_server_topology_without_paths_or_keys(monkeypatch) -> None:
    monkeypatch.setattr("hera.tools.platform.node", lambda: "instance-test")
    result = asyncio.run(run_tool("system.status", {}, MemoryStore(":memory:")))
    assert result["status"] == "ok"
    assert result["topology"] == "always-on Oracle VM; laptop and phone are clients"
    assert "path" not in result
    assert "api_key" not in result
    assert "/home/" not in str(result)


def test_run_no_approval_tool_endpoint(monkeypatch) -> None:
    _fresh_memory(monkeypatch)

    async def fake(args):
        return {"text": "hello"}

    register(Tool("screen.read", "d", frozenset({"read"}), requires_approval=False, run=fake))
    r = client.post("/api/v1/tools/screen.read/run", json={"args": {}})
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["text"] == "hello"


def test_approval_flow_endpoint(monkeypatch) -> None:
    memory = _fresh_memory(monkeypatch)

    async def fake(args):
        return {"path": "/tmp/x.png", "bytes": 4}

    register(Tool("camera.capture", "d", frozenset({"read"}), requires_approval=True, run=fake))

    r1 = client.post("/api/v1/tools/camera.capture/run", json={"args": {}})
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["status"] == "pending"
    aid = body1["approval_id"]
    memory.meta_set(f"pending_turn:{aid}", '{"session_id":"ses_direct"}')

    r2 = client.post(f"/api/v1/approvals/{aid}/resolve", json={"decision": "approve"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "approved"

    r3 = client.post("/api/v1/tools/camera.capture/run", json={"args": {}, "approval_id": aid})
    assert r3.json()["status"] == "ok"
    assert r3.json()["path"] == "/tmp/x.png"
    assert memory.meta_get(f"pending_turn:{aid}") is None


def test_run_denied_tool_endpoint(monkeypatch) -> None:
    m = _fresh_memory(monkeypatch)

    async def fake(args):
        return {"done": True}

    register(Tool("camera.capture", "d", frozenset({"read"}), requires_approval=True, run=fake))

    aid = m.approval_request("camera.capture", "{}")
    m.approval_resolve(aid, "deny")

    r = client.post("/api/v1/tools/camera.capture/run", json={"args": {}, "approval_id": aid})
    assert r.json()["status"] == "denied"


def test_unknown_tool_endpoint_is_404() -> None:
    assert client.post("/api/v1/tools/nope/run", json={}).status_code == 404


def test_approval_binding_covers_full_arguments_beyond_display() -> None:
    ran: list[dict] = []

    async def action(args):
        ran.append(args)
        return {"done": True}

    register(
        Tool("test.longargs", "d", frozenset({"change"}), requires_approval=True, run=action)
    )
    memory = MemoryStore(":memory:")
    original = {"text": "a" * 300}

    pending = asyncio.run(run_tool("test.longargs", original, memory))
    assert pending["status"] == "pending"
    aid = pending["approval_id"]
    memory.approval_resolve(aid, "approve")

    # Shares the first 200 display characters; the digest must still reject it.
    tampered = {"text": "a" * 300 + "EVIL"}
    blocked = asyncio.run(run_tool("test.longargs", tampered, memory, approval_id=aid))
    assert blocked["status"] == "denied"
    assert ran == []

    # The exact arguments still run under the same approval.
    ok = asyncio.run(run_tool("test.longargs", original, memory, approval_id=aid))
    assert ok["status"] == "ok"
    assert ran == [original]


def test_approval_binding_is_order_independent() -> None:
    ran: list[dict] = []

    async def action(args):
        ran.append(args)
        return {"done": True}

    register(
        Tool("test.ordered", "d", frozenset({"change"}), requires_approval=True, run=action)
    )
    memory = MemoryStore(":memory:")
    pending = asyncio.run(run_tool("test.ordered", {"a": 1, "b": 2}, memory))
    memory.approval_resolve(pending["approval_id"], "approve")
    ok = asyncio.run(
        run_tool("test.ordered", {"b": 2, "a": 1}, memory, approval_id=pending["approval_id"])
    )
    assert ok["status"] == "ok"
    assert ran == [{"b": 2, "a": 1}]


def test_resolve_rejects_repeated_resolution(monkeypatch) -> None:
    _fresh_memory(monkeypatch)

    async def fake(args):
        return {}

    register(
        Tool("camera.capture", "d", frozenset({"read"}), requires_approval=True, run=fake)
    )
    pending = client.post("/api/v1/tools/camera.capture/run", json={"args": {}})
    aid = pending.json()["approval_id"]

    first = client.post(f"/api/v1/approvals/{aid}/resolve", json={"decision": "approve"})
    assert first.status_code == 200
    again = client.post(f"/api/v1/approvals/{aid}/resolve", json={"decision": "deny"})
    assert again.status_code == 409


def test_deny_clears_pending_turn_metadata(monkeypatch) -> None:
    m = _fresh_memory(monkeypatch)
    aid = m.approval_request("camera.capture", "{}")
    m.meta_set(f"pending_turn:{aid}", "{}")

    response = client.post(f"/api/v1/approvals/{aid}/resolve", json={"decision": "deny"})
    assert response.status_code == 200
    assert m.meta_get(f"pending_turn:{aid}") is None
