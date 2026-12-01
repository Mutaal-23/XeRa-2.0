"""Delegation to the local OpenCode CLI: allowlists, argv, parsing and cost."""

from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import pytest

from hera import opencode as oc
from hera.memory import MemoryStore
from hera.tools import register_builtin, run_tool

FAKE = """#!/usr/bin/env python3
import json, sys

prompt = sys.argv[-1]
print(json.dumps({"type": "step_start", "sessionID": "ses_fake"}))
print(json.dumps({
    "type": "tool_use",
    "sessionID": "ses_fake",
    "part": {"type": "tool", "tool": "edit",
             "state": {"status": "completed", "title": "edit src/app.py"}},
}))
print(json.dumps({
    "type": "text",
    "sessionID": "ses_fake",
    "part": {"type": "text", "text": "Done: " + prompt},
}))
print(json.dumps({
    "type": "step_finish",
    "sessionID": "ses_fake",
    "part": {"type": "step-finish", "reason": "stop",
             "cost": 0.002, "tokens": {"input": 1200, "output": 80}},
}))
"""


@pytest.fixture(autouse=True)
def _builtin_tools():
    register_builtin()
    yield


@pytest.fixture()
def memory():
    store = MemoryStore(":memory:")
    store.message_add("ses", "user", "user", "hi")
    return store


@pytest.fixture()
def fake_binary(tmp_path: Path) -> Path:
    script = tmp_path / "opencode"
    script.write_text(FAKE, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@pytest.fixture()
def config(fake_binary: Path, tmp_path: Path) -> oc.OpencodeConfig:
    return oc.OpencodeConfig(
        command=str(fake_binary),
        default_model="fake/model-a",
        allowed_models=("fake/model-a",),
        default_agent="build",
        allowed_agents=("build", "plan"),
        allowed_roots=(tmp_path,),
    )


# -- configuration ----------------------------------------------------------


def test_missing_config_file_falls_back_to_safe_defaults(tmp_path: Path) -> None:
    cfg = oc.load_config(tmp_path / "absent.yaml")
    assert cfg.default_model == oc.DEFAULT_MODEL
    assert cfg.allowed_models == (oc.DEFAULT_MODEL,)
    assert cfg.allow_auto is False
    assert cfg.timeout == oc.DEFAULT_TIMEOUT


def test_config_reader_rejects_bad_values(tmp_path: Path) -> None:
    path = tmp_path / "opencode.yaml"
    path.write_text(
        "command: opencode\n"
        "default_model: fake/model\n"
        "allowed_models: [fake/model]\n"
        "timeout_seconds: 5\n"
        "max_output_chars: 4\n"
        "allow_auto: 'yes'\n",
        encoding="utf-8",
    )
    cfg = oc.load_config(path)
    assert cfg.timeout == oc.DEFAULT_TIMEOUT  # 5 is below the 30s floor
    assert cfg.max_output == oc.MAX_OUTPUT  # 4 is below the 500 floor
    assert cfg.allow_auto is False


def test_project_root_is_always_allowed(tmp_path: Path) -> None:
    cfg = oc.OpencodeConfig(allowed_roots=())
    assert oc.PROJECT_ROOT in cfg.roots()


# -- directory, model and agent allowlists ----------------------------------


def test_directory_must_stay_inside_an_allowed_root(config: oc.OpencodeConfig) -> None:
    # The XeRa project is the default working directory.
    assert oc.resolve_directory(config, None) == oc.PROJECT_ROOT.resolve()
    # A relative path is looked up inside every allowed root.
    assert oc.resolve_directory(config, "server") == (oc.PROJECT_ROOT / "server").resolve()
    inside = oc.resolve_directory(config, str(config.allowed_roots[0]))
    assert inside == config.allowed_roots[0].resolve()
    with pytest.raises(oc.OpencodeError):
        oc.resolve_directory(config, "/etc")
    with pytest.raises(oc.OpencodeError):
        oc.resolve_directory(config, "no-such-directory-here")


def test_unlisted_model_is_rejected(config: oc.OpencodeConfig) -> None:
    with pytest.raises(oc.OpencodeError):
        oc.resolve_model(config, "opencode-go/expensive")
    assert oc.resolve_model(config, "fake/model-a") == "fake/model-a"
    # A variant suffix names the same allowed model.
    assert oc.resolve_model(config, "fake/model-a#low") == "fake/model-a"
    assert oc.resolve_model(config, "FAKE/MODEL-A") == "fake/model-a"


def test_unlisted_agent_is_rejected(config: oc.OpencodeConfig) -> None:
    with pytest.raises(oc.OpencodeError):
        oc.resolve_agent(config, "root")
    assert oc.resolve_agent(config, "plan") == "plan"


def test_auto_is_refused_unless_the_owner_enabled_it(config: oc.OpencodeConfig) -> None:
    with pytest.raises(oc.OpencodeError):
        oc.run("do work", config=config, auto=True)


def test_prompt_is_bounded(config: oc.OpencodeConfig) -> None:
    with pytest.raises(oc.OpencodeError):
        oc.run("x" * (config.max_prompt + 1), config=config)


# -- running ----------------------------------------------------------------


def test_run_returns_text_tools_and_cost(config: oc.OpencodeConfig) -> None:
    result = oc.run("fix the parser", config=config)
    assert result["text"] == "Done: fix the parser"
    assert result["session"] == "ses_fake"
    assert result["cost_usd"] == 0.002
    assert result["tokens"] == {"input": 1200, "output": 80}
    assert result["tools"] == [{"tool": "edit", "status": "completed", "title": "edit src/app.py"}]
    assert result["model"] == "fake/model-a"
    assert result["agent"] == "build"


def test_run_reports_a_nonzero_exit(tmp_path: Path) -> None:
    binary = tmp_path / "opencode"
    binary.write_text("#!/bin/sh\necho boom >&2\nexit 3\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(command=str(binary), allowed_roots=(tmp_path,))
    result = oc.run("do it", config=cfg)
    assert "exited with 3" in result["error"]
    assert "boom" in result["error"]


def test_run_reports_a_timeout(tmp_path: Path) -> None:
    binary = tmp_path / "opencode"
    binary.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(command=str(binary), allowed_roots=(tmp_path,))
    result = oc.run("slow", config=cfg, timeout=30)
    assert "did not finish" in result["error"]


def test_missing_binary_is_reported() -> None:
    cfg = oc.OpencodeConfig(command="opencode-does-not-exist")
    with pytest.raises(oc.OpencodeError):
        oc.run("hello", config=cfg)
    assert oc.status(cfg)["configured"] is False


# -- tools ------------------------------------------------------------------


def _tool(name: str, args: dict, memory: MemoryStore) -> dict:
    async def go() -> dict:
        return await run_tool(name, args, memory)

    return asyncio.run(go())


def test_opencode_run_is_approval_gated(memory: MemoryStore) -> None:
    out = _tool("opencode.run", {"prompt": "add a test"}, memory)
    assert out["status"] == "pending"
    assert "approval_id" in out


def test_opencode_status_needs_no_approval(memory: MemoryStore) -> None:
    out = _tool("opencode.status", {}, memory)
    assert out["status"] == "ok"
    assert "default_model" in out
    assert "allowed_roots" in out


def test_unknown_model_is_rejected_before_approval(memory: MemoryStore) -> None:
    out = _tool(
        "opencode.run",
        {"prompt": "add a test", "model": "opencode-go/expensive-model"},
        memory,
    )
    assert out["status"] == "invalid"
    assert "allowed list" in out["error"]


def test_directory_outside_the_roots_is_rejected(memory: MemoryStore) -> None:
    out = _tool("opencode.run", {"prompt": "add a test", "directory": "/etc"}, memory)
    assert out["status"] == "invalid"
    assert "outside the allowed roots" in out["error"]


# -- exact argv -------------------------------------------------------------

ARGV_FAKE = """#!/usr/bin/env python3
import json, sys
print(json.dumps({
    "type": "text",
    "sessionID": "ses_argv",
    "part": {"type": "text", "text": "ARGV:" + json.dumps(sys.argv[1:])},
}))
"""


def test_argv_is_exact_and_standalone(tmp_path: Path) -> None:
    binary = tmp_path / "opencode"
    binary.write_text(ARGV_FAKE, encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(
        command=str(binary),
        allowed_roots=(tmp_path,),
        default_model="fake/model-a",
        allowed_models=("fake/model-a",),
        allowed_agents=("build", "plan"),
    )
    result = oc.run("hello there", config=cfg, session="ses_x", agent="plan")
    argv = json.loads(result["text"][len("ARGV:") :])
    assert argv[:2] == ["run", "--standalone"]
    assert argv[argv.index("--format") + 1] == "json"
    assert argv[argv.index("--model") + 1] == "fake/model-a"
    assert argv[argv.index("--agent") + 1] == "plan"
    assert argv[argv.index("--session") + 1] == "ses_x"
    # The prompt is one argv element after "--", never a shell string.
    assert argv[-2:] == ["--", "hello there"]
    assert "--auto" not in argv


def test_child_env_points_pwd_at_the_working_directory(tmp_path: Path) -> None:
    env = oc._child_env(tmp_path)
    assert env["PWD"] == str(tmp_path)
    assert not any(key.startswith(("HERA_", "XERA_")) for key in env)


def test_agent_names_are_case_insensitive_and_general_maps_to_build(
    config: oc.OpencodeConfig,
) -> None:
    assert oc.resolve_agent(config, "PLAN") == "plan"
    assert oc.resolve_agent(config, "General") == "build"
    with pytest.raises(oc.OpencodeError):
        oc.resolve_agent(config, "root")


def test_the_agent_argument_is_called_mode_to_avoid_the_injected_agent_id(
    memory: MemoryStore,
) -> None:
    """XeRa injects its own ``agent`` (hera) into every tool call.

    The OpenCode agent therefore travels as ``mode``; using ``agent`` would be
    overwritten with ``hera`` and rejected by the allowlist.
    """
    out = _tool("opencode.run", {"prompt": "add a test", "mode": "plan"}, memory)
    assert out["status"] == "pending"
    pending = memory.approval_get(out["approval_id"])
    assert pending is not None
    assert '"mode": "plan"' in pending["subject"]


# -- model fallback ---------------------------------------------------------

FALLBACK_FAKE = """#!/usr/bin/env python3
import json, sys

model = sys.argv[sys.argv.index("--model") + 1]
if model != "fake/free":
    print("Error: Model unavailable: " + model, file=sys.stderr)
    sys.exit(1)
print(json.dumps({
    "type": "text",
    "sessionID": "ses_fb",
    "part": {"type": "text", "text": "ran on " + model},
}))
"""


def test_a_blocked_free_model_falls_back_to_the_next_one(tmp_path: Path) -> None:
    binary = tmp_path / "opencode"
    binary.write_text(FALLBACK_FAKE, encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(
        command=str(binary),
        allowed_roots=(tmp_path,),
        default_model="fake/blocked",
        allowed_models=("fake/blocked", "fake/free"),
        fallback_models=("fake/free",),
    )
    result = oc.run("do the thing", config=cfg)
    assert result["text"] == "ran on fake/free"
    assert result["model"] == "fake/free"
    assert result["fallback_from"] == "fake/blocked"


def test_a_real_task_failure_is_not_retried(tmp_path: Path) -> None:
    binary = tmp_path / "opencode"
    binary.write_text("#!/bin/sh\necho 'boom: broken pipe' >&2\nexit 2\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(
        command=str(binary),
        allowed_roots=(tmp_path,),
        default_model="fake/blocked",
        allowed_models=("fake/blocked", "fake/free"),
        fallback_models=("fake/free",),
    )
    result = oc.run("do the thing", config=cfg)
    assert "exited with 2" in result["error"]
    assert "model" in result
    assert "fallback_from" not in result


def test_a_timed_out_free_model_falls_back(tmp_path: Path) -> None:
    """A free model that never answers must not stall the turn."""
    binary = tmp_path / "opencode"
    binary.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  *fake/slow*) sleep 60 ;;\n"
        '  *) echo \'{"type":"text","sessionID":"s","part":{"type":"text","text":"fast answer"}}\' ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    cfg = oc.OpencodeConfig(
        command=str(binary),
        allowed_roots=(tmp_path,),
        default_model="fake/slow",
        allowed_models=("fake/slow", "fake/fast"),
        fallback_models=("fake/fast",),
        timeout=30,
        max_timeout=60,
    )
    result = oc.run("do it", config=cfg, timeout=30)
    assert result["text"] == "fast answer"
    assert result["fallback_from"] == "fake/slow"


# -- background jobs --------------------------------------------------------


def test_a_job_starts_immediately_and_reports_back_when_done(monkeypatch) -> None:
    from hera import jobs
    from hera.memory import MemoryStore

    memory = MemoryStore(":memory:")
    memory.message_add("ses", "user", "user", "hi")
    events: list[tuple[str, str, dict]] = []

    async def fake_publish(event_type, session_id, payload=None, turn_id=None):
        events.append((str(event_type), session_id, payload or {}))

    def fake_run(prompt, **kwargs):
        return {
            "text": "Fixed the parser and ran the tests.",
            "model": "fake/free",
            "duration_s": 12.5,
            "cost_usd": 0.0,
            "tools": [{"tool": "edit"}],
        }

    monkeypatch.setattr("hera.opencode.run", fake_run)
    monkeypatch.setattr("hera.events.bus.publish", fake_publish)

    async def scenario():
        row = jobs.start(
            memory,
            session_id="ses",
            agent="hera",
            prompt="fix the parser",
            mode="build",
        )
        assert row["status"] == "running"
        await jobs._RUNNING[row["id"]]
        return row

    row = asyncio.run(scenario())
    stored = json.loads(memory.meta_get(f"job:{row['id']}"))
    assert stored["status"] == "done"
    assert "Fixed the parser" in stored["summary"]

    kinds = [kind for kind, _, _ in events]
    assert kinds == [
        "EventType.TURN_STARTED",
        "EventType.TURN_TOKEN",
        "EventType.TURN_ENDED",
    ]
    delivered = events[1][2]["text"]
    assert "Fixed the parser" in delivered
    assert "fake/free" in delivered and "12.5s" in delivered

    history = [row[1] for row in memory.recent_messages("ses")]
    assert any("Fixed the parser" in text for text in history)


def test_a_failed_job_reports_the_error(monkeypatch) -> None:
    from hera import jobs
    from hera.memory import MemoryStore

    memory = MemoryStore(":memory:")

    async def fake_publish(*args, **kwargs):
        return None

    def fake_run(prompt, **kwargs):
        return {"error": "opencode did not finish within 180s"}

    monkeypatch.setattr("hera.opencode.run", fake_run)
    monkeypatch.setattr("hera.events.bus.publish", fake_publish)

    async def scenario():
        row = jobs.start(memory, session_id="ses", agent="hera", prompt="slow task")
        await jobs._RUNNING[row["id"]]
        return row

    row = asyncio.run(scenario())
    stored = json.loads(memory.meta_get(f"job:{row['id']}"))
    assert stored["status"] == "error"
    assert "did not finish" in stored["summary"]


def test_interrupted_jobs_are_recovered_on_startup() -> None:
    from hera import jobs
    from hera.memory import MemoryStore

    memory = MemoryStore(":memory:")
    memory.meta_set(
        "job:abc",
        json.dumps(
            {
                "id": "abc",
                "session_id": "ses",
                "agent": "hera",
                "prompt": "p",
                "mode": "build",
                "status": "running",
            }
        ),
    )
    assert jobs.recover(memory) == 1
    assert json.loads(memory.meta_get("job:abc"))["status"] == "interrupted"


def test_opencode_run_tool_returns_a_job_immediately(memory: MemoryStore) -> None:
    out = _tool("opencode.run", {"prompt": "add a test", "mode": "plan"}, memory)
    assert out["status"] == "pending"
    assert "approval_id" in out
