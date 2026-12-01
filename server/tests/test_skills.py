"""Owner-defined skills: loading, validation, approval, exact argv, timeout."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest
import yaml

from hera import skills
from hera.memory import MemoryStore
from hera.skills import (
    SkillError,
    build_argv,
    get_skill,
    list_skills,
    run_skill,
    validate_skill_args,
)
from hera.tools import register_builtin, run_tool


@pytest.fixture(autouse=True)
def _builtins() -> None:
    register_builtin()


def _config(tmp_path, monkeypatch, rows) -> None:
    path = tmp_path / "skills.yaml"
    path.write_text(yaml.safe_dump({"skills": rows}), encoding="utf-8")
    monkeypatch.setattr(skills, "CONFIG_PATH", path)


def _row(tmp_path, **overrides) -> dict:
    row = {
        "id": "demo",
        "name": "Demo",
        "description": "demo skill",
        "permissions": ["read"],
        "safe": True,
        "command": [sys.executable, "-c", "print('hi')"],
        "cwd": str(tmp_path),
        "timeout": 30,
    }
    row.update(overrides)
    return row


# -- loading and validation -------------------------------------------------


def test_loads_valid_skills_and_skips_invalid_rows(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(tmp_path, id="good"),
            _row(tmp_path, id="../bad"),
            _row(tmp_path, id="no-name", name=""),
            _row(tmp_path, id="string-command", command="rm -rf /"),
            _row(tmp_path, id="empty-command", command=[]),
            _row(tmp_path, id="bad-permission", permissions=["admin"]),
            _row(tmp_path, id="bad-timeout", timeout=0),
            _row(tmp_path, id="bad-timeout-type", timeout="30"),
            _row(tmp_path, id="bad-timeout-bool", timeout=True),
            _row(tmp_path, id="bad-placeholder", command=["/bin/echo", "{missing}"]),
            _row(tmp_path, id="bad-arg-name", args={"bad-name": {"type": "string"}}),
            _row(tmp_path, id="bad-arg-type", args={"x": {"type": "list"}}),
            _row(tmp_path, id="bad-arg-required", args={"x": {"type": "string", "required": "yes"}}),
        ],
    )
    assert [skill.id for skill in list_skills()] == ["good"]


def test_duplicate_ids_keep_the_first(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [_row(tmp_path, id="dup", name="First"), _row(tmp_path, id="dup", name="Second")],
    )
    skills_found = list_skills()
    assert len(skills_found) == 1
    assert skills_found[0].name == "First"


def test_unknown_skill_raises(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, [])
    with pytest.raises(SkillError):
        get_skill("ghost")


def test_timeout_bounds_are_enforced(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(tmp_path, id="low", timeout=1),
            _row(tmp_path, id="high", timeout=600),
            _row(tmp_path, id="too-high", timeout=601),
        ],
    )
    assert [skill.id for skill in list_skills()] == ["low", "high"]


def test_null_cwd_means_home(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, [_row(tmp_path, id="home", cwd=None)])
    skill = get_skill("home")
    assert skill.cwd == Path.home().resolve()


# -- approval resolution ----------------------------------------------------


def test_approval_defaults_to_required(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(tmp_path, id="default", safe=False),
            _row(tmp_path, id="safe-read", safe=True, permissions=["read"]),
            _row(tmp_path, id="safe-exec", safe=True, permissions=["execute"]),
            _row(tmp_path, id="safe-change", safe=True, permissions=["change"]),
            _row(tmp_path, id="safe-network", safe=True, permissions=["network"]),
            _row(tmp_path, id="safe-but-forced", safe=True, approval=True),
            _row(tmp_path, id="not-safe", safe=False, approval=False),
        ],
    )
    required = {
        skill.id: skill.requires_approval for skill in list_skills()
    }
    assert required == {
        "default": True,
        "safe-read": False,
        "safe-exec": False,
        "safe-change": True,
        "safe-network": True,
        "safe-but-forced": True,
        "not-safe": True,
    }


# -- arguments --------------------------------------------------------------


def test_args_validation_and_exact_substitution(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(
                tmp_path,
                id="echo",
                command=["/bin/echo", "{greeting}", "{count}"],
                args={
                    "greeting": {"type": "string", "required": True},
                    "count": {"type": "integer"},
                },
            )
        ],
    )
    skill = get_skill("echo")
    missing = validate_skill_args(skill, {})
    assert missing is not None and missing.startswith("missing required argument: ")
    assert validate_skill_args(skill, {"greeting": "hi", "count": "x"}) == (
        "argument count must be integer"
    )
    assert validate_skill_args(skill, {"greeting": "hi", "extra": 1}) == (
        "unknown skill argument(s): extra"
    )
    assert validate_skill_args(skill, {"greeting": "hi", "count": 3}) is None
    assert validate_skill_args(skill, {"greeting": "bad\x00", "count": 3}) == (
        "argument greeting must not contain NUL"
    )

    argv = build_argv(skill, {"greeting": "hello world", "count": 3})
    # A value with a space stays one argv token; no shell is involved.
    assert argv == ["/bin/echo", "hello world", "3"]


def test_boolean_argument_renders_portably(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [_row(tmp_path, id="flag", command=["/bin/echo", "{on}"], args={"on": {"type": "boolean"}})],
    )
    skill = get_skill("flag")
    assert build_argv(skill, {"on": True}) == ["/bin/echo", "true"]
    assert build_argv(skill, {"on": False}) == ["/bin/echo", "false"]


# -- execution --------------------------------------------------------------


def test_run_skill_uses_exact_argv_without_shell(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [_row(tmp_path, id="echo", command=["/bin/echo", "{greeting}"],
              args={"greeting": {"type": "string"}})],
    )
    seen = {}

    async def runner(argv, cwd, timeout):
        seen.update(argv=argv, cwd=cwd, timeout=timeout)
        return {"exit_code": 0, "timed_out": False, "stdout": "ok", "stderr": ""}

    result = asyncio.run(run_skill("echo", {"greeting": "a b"}, runner=runner))
    assert seen["argv"] == ("/bin/echo", "a b")
    assert seen["cwd"] == str(tmp_path)
    assert seen["timeout"] == 30
    assert result == {
        "skill": "echo",
        "exit_code": 0,
        "timed_out": False,
        "stdout": "ok",
        "stderr": "",
        "text": "Skill 'Demo' finished.",
    }


def test_run_skill_never_passes_a_shell_kwarg(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, [_row(tmp_path, id="echo", command=["/bin/echo", "hi"])])
    calls = []

    class FakeProc:
        returncode = 0

        async def communicate(self):
            return b"hi\n", b""

    async def fake_exec(*argv, **kwargs):
        calls.append((argv, kwargs))
        return FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    asyncio.run(run_skill("echo", {}))

    assert calls[0][0] == ("/bin/echo", "hi")
    assert "shell" not in calls[0][1]
    assert calls[0][1]["cwd"] == str(tmp_path)


def test_timeout_kills_the_process(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(
                tmp_path,
                id="slow",
                command=[sys.executable, "-c", "import time; time.sleep(5)"],
                timeout=1,
            )
        ],
    )
    started = time.monotonic()
    result = asyncio.run(run_skill("slow", {}))
    elapsed = time.monotonic() - started

    assert result["timed_out"] is True
    assert result["exit_code"] is None
    assert elapsed < 4
    assert "timed out" in result["text"]


def test_disabled_skill_is_un_runnable(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, [_row(tmp_path, id="off", enabled=False)])
    with pytest.raises(SkillError):
        asyncio.run(run_skill("off", {}))


def test_missing_cwd_is_rejected(tmp_path, monkeypatch) -> None:
    missing = tmp_path / "does-not-exist"
    _config(tmp_path, monkeypatch, [_row(tmp_path, id="lost", cwd=str(missing))])
    skill = get_skill("lost")
    assert skill.public()["cwd_available"] is False
    with pytest.raises(SkillError):
        asyncio.run(run_skill("lost", {}))


# -- the tool gate ----------------------------------------------------------


def test_skills_router_lists_owner_skills(tmp_path, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from hera.api.skills import router as skills_router

    _config(tmp_path, monkeypatch, [_row(tmp_path, id="listed", name="Listed")])
    app = FastAPI()
    app.include_router(skills_router)
    response = TestClient(app).get("/api/v1/skills")
    assert response.status_code == 200
    assert [skill["id"] for skill in response.json()["skills"]] == ["listed"]


def test_skill_list_tool_reports_permissions_and_approval(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(tmp_path, id="demo", name="Demo", permissions=["read"], safe=True),
            _row(tmp_path, id="risky", name="Risky", permissions=["network"], safe=False),
        ],
    )
    result = asyncio.run(run_tool("skill.list", {}, MemoryStore(":memory:")))
    assert result["status"] == "ok"
    rows = {row["id"]: row for row in result["skills"]}
    assert rows["demo"]["permissions"] == ["read"]
    assert rows["demo"]["requires_approval"] is False
    assert rows["risky"]["permissions"] == ["network"]
    assert rows["risky"]["requires_approval"] is True


def test_skill_run_requires_approval_then_runs(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [_row(tmp_path, id="runme", safe=False,
              command=[sys.executable, "-c", "print('hello')"])],
    )
    memory = MemoryStore(":memory:")

    pending = asyncio.run(run_tool("skill.run", {"id": "runme", "args": {}}, memory))
    assert pending["status"] == "pending"
    assert len(memory.approvals_pending()) == 1

    memory.approval_resolve(pending["approval_id"], "approve")
    done = asyncio.run(
        run_tool(
            "skill.run",
            {"id": "runme", "args": {}},
            memory,
            approval_id=pending["approval_id"],
        )
    )
    assert done["status"] == "ok"
    assert "hello" in done["stdout"]
    assert done["exit_code"] == 0
    assert memory.verify_audit_chain() is True


def test_safe_skill_runs_without_approval(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [_row(tmp_path, id="safe", safe=True, permissions=["read"],
              command=[sys.executable, "-c", "print('safe')"])],
    )
    memory = MemoryStore(":memory:")
    result = asyncio.run(run_tool("skill.run", {"id": "safe", "args": {}}, memory))
    assert result["status"] == "ok"
    assert "safe" in result["stdout"]
    assert memory.approvals_pending() == []


def test_unknown_skill_is_invalid_without_an_approval(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, [])
    memory = MemoryStore(":memory:")
    result = asyncio.run(run_tool("skill.run", {"id": "ghost", "args": {}}, memory))
    assert result["status"] == "invalid"
    assert "unknown skill" in result["error"]
    assert memory.approvals_pending() == []
    assert memory.conn.execute(
        "SELECT 1 FROM audit WHERE action = 'tool.invalid'"
    ).fetchone()


def test_disabled_skill_is_blocked_before_running(tmp_path, monkeypatch) -> None:
    marker = tmp_path / "ran.txt"
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(
                tmp_path,
                id="off",
                enabled=False,
                command=[sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
            )
        ],
    )
    memory = MemoryStore(":memory:")
    result = asyncio.run(run_tool("skill.run", {"id": "off", "args": {}}, memory))
    assert result["status"] == "invalid"
    assert "disabled" in result["error"]
    assert not marker.exists()
    assert memory.approvals_pending() == []


def test_skill_args_are_validated_before_approval(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(
                tmp_path,
                id="counted",
                safe=False,
                command=["/bin/echo", "{count}"],
                args={"count": {"type": "integer", "required": True}},
            )
        ],
    )
    memory = MemoryStore(":memory:")

    missing = asyncio.run(run_tool("skill.run", {"id": "counted", "args": {}}, memory))
    wrong = asyncio.run(
        run_tool("skill.run", {"id": "counted", "args": {"count": "many"}}, memory)
    )
    assert missing["status"] == "invalid"
    assert wrong["status"] == "invalid"
    assert memory.approvals_pending() == []


def test_approval_is_bound_to_the_skill_args(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        [
            _row(
                tmp_path,
                id="counted",
                safe=False,
                command=["/bin/echo", "{count}"],
                args={"count": {"type": "integer", "required": True}},
            )
        ],
    )
    memory = MemoryStore(":memory:")
    pending = asyncio.run(
        run_tool("skill.run", {"id": "counted", "args": {"count": 1}}, memory)
    )
    assert pending["status"] == "pending"
    memory.approval_resolve(pending["approval_id"], "approve")

    # Same skill id, different arguments: the bound digest must reject it.
    swapped = asyncio.run(
        run_tool(
            "skill.run",
            {"id": "counted", "args": {"count": 2}},
            memory,
            approval_id=pending["approval_id"],
        )
    )
    assert swapped["status"] == "denied"
