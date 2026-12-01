"""Hera can read and change her own code, behind the approval gate."""


import pytest

from hera.orchestration import _parse_tool_call, build_plan, run_turn, tool_system_block
from hera.persona import load_persona

persona = load_persona()
from hera.tools import (
    _approval_subject,
    all_tools,
    denied,
    get,
    in_scope,
    register_builtin,
    run_tool,
)


@pytest.fixture(autouse=True)
def _builtin_tools():
    register_builtin()
    yield


def _memory_with_user():
    from hera.memory import MemoryStore

    m = MemoryStore(":memory:")
    m.message_add("ses", "user", "user", "hi")
    return m


# -- scope and safety -------------------------------------------------------


def test_code_read_returns_a_file_inside_scope() -> None:
    memory = _memory_with_user()
    import asyncio

    async def run():
        return await run_tool("code.read", {"path": "README.md"}, memory)

    out = asyncio.run(run())
    assert out["status"] == "ok"
    assert "XeRa" in out["text"]


def test_code_read_rejects_paths_outside_the_project() -> None:
    import asyncio

    memory = _memory_with_user()

    async def run():
        return await run_tool("code.read", {"path": "/etc/passwd"}, memory)

    out = asyncio.run(run())
    assert out["status"] == "ok"  # run_tool succeeded
    assert "error" in out  # but the tool refused the path


def test_denied_paths_cannot_be_read() -> None:

    from hera.tools import PROJECT_ROOT

    for path in (".env", "server/.env", "server/data/hera.db", "app/dist/index.html"):
        assert denied(PROJECT_ROOT / path), path
        assert not in_scope(PROJECT_ROOT / path), path


def test_code_edit_requires_approval(monkeypatch) -> None:
    import asyncio

    memory = _memory_with_user()

    async def run():
        return await run_tool(
            "code.edit",
            {"path": "README.md", "old_string": "XeRa 2.0", "new_string": "XeRa 2.1"},
            memory,
        )

    out = asyncio.run(run())
    assert out["status"] == "pending"
    assert "approval_id" in out


def test_code_edit_replaces_once_approved(monkeypatch, tmp_path) -> None:
    import asyncio

    import hera.tools as tools_mod

    memory = _memory_with_user()
    args = {"path": "probe.md", "old_string": "alpha", "new_string": "beta"}
    approval = memory.approval_request("code.edit", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")

    probe = tmp_path / "probe.md"
    probe.write_text("alpha\n", encoding="utf-8")
    monkeypatch.setattr(tools_mod, "PROJECT_ROOT", tmp_path)

    async def run():
        return await run_tool("code.edit", args, memory, approval_id=approval)

    out = asyncio.run(run())
    assert out["status"] == "ok"
    assert probe.read_text(encoding="utf-8") == "beta\n"


def test_code_edit_rejects_ambiguous_replacement(monkeypatch, tmp_path) -> None:
    import asyncio

    import hera.tools as tools_mod

    memory = _memory_with_user()
    probe = tmp_path / "probe.md"
    probe.write_text("same\nsame\n", encoding="utf-8")
    monkeypatch.setattr(tools_mod, "PROJECT_ROOT", tmp_path)

    args = {"path": "probe.md", "old_string": "same", "new_string": "X"}
    approval = memory.approval_request("code.edit", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")

    async def run():
        return await run_tool("code.edit", args, memory, approval_id=approval)

    out = asyncio.run(run())
    assert "multiple times" in str(out.get("error", ""))
    assert probe.read_text(encoding="utf-8") == "same\nsame\n"


def test_code_run_rejects_unknown_commands() -> None:
    import asyncio

    memory = _memory_with_user()
    args = {"command": "rm -rf /"}
    approval = memory.approval_request("code.run", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")

    async def run():
        return await run_tool("code.run", args, memory, approval_id=approval)

    out = asyncio.run(run())
    assert "not allowed" in str(out.get("error", ""))


def test_code_run_rejects_arbitrary_interpreter_and_package_scripts() -> None:
    import asyncio

    for command in (
        "python -c 'print(1)'",
        "python3 -c 'print(1)'",
        "npm run deploy",
        "npx evil-package",
        "git push origin main",
    ):
        memory = _memory_with_user()
        args = {"command": command}
        approval = memory.approval_request("code.run", _approval_subject(args), ttl_seconds=300)
        memory.approval_resolve(approval, "approve")
        out = asyncio.run(run_tool("code.run", args, memory, approval_id=approval))
        assert "not allowed" in str(out.get("error", ""))


def test_code_run_runs_git_status(monkeypatch) -> None:
    import asyncio


    memory = _memory_with_user()
    args = {"command": "git status --short"}
    approval = memory.approval_request("code.run", _approval_subject(args), ttl_seconds=300)
    memory.approval_resolve(approval, "approve")

    async def run():
        return await run_tool("code.run", args, memory, approval_id=approval)

    out = asyncio.run(run())
    assert out["status"] == "ok"
    assert "exit_code" in out


# -- the protocol -----------------------------------------------------------


def test_tool_call_parsing() -> None:
    good = '{"tool": "code.read", "args": {"path": "README.md"}}'
    assert _parse_tool_call(good) == {"tool": "code.read", "args": {"path": "README.md"}}
    assert _parse_tool_call('{"tool": "code.read"}') == {"tool": "code.read", "args": {}}
    assert _parse_tool_call("Just talking.") is None
    assert _parse_tool_call('{"tool": ""}') is None
    assert _parse_tool_call('Here: {"tool": "code.read"}') is None


def test_system_prompt_lists_the_tools() -> None:
    block = tool_system_block()
    assert "code.read" in block
    assert "code.edit" in block
    assert '{"tool":' in block


def test_a_turn_can_call_a_tool_and_answer_with_the_result() -> None:
    import asyncio

    memory = _memory_with_user()
    emitted = []

    async def emit(event_type, payload):
        emitted.append((event_type, payload))

    class FakeProvider:
        """First answer is a tool call; the second answers with the result."""

        def __init__(self) -> None:
            self.rounds = 0

        async def deltas(self, messages):
            self.rounds += 1
            self.last_messages = messages
            if self.rounds == 1:
                yield '{"tool": "code.read", "args": {"path": "README.md"}}'
            else:
                yield f"Read {len(messages)} messages."

    provider = FakeProvider()
    plan = build_plan(question="read your readme", persona=persona, memory=memory)

    async def scenario():
        return await run_turn(
            plan=plan,
            make_deltas=provider.deltas,
            memory=memory,
            emit=emit,
            question="read your readme",
            model="fake",
            session_id="ses",
        )

    answer = asyncio.run(scenario())
    assert provider.rounds == 2
    assert any(event_type == "turn.cleared" for event_type, _ in emitted)
    statuses = [payload for event_type, payload in emitted if event_type == "turn.status"]
    assert {"stage": "tool_run", "label": "Reading the project…", "tool": "code.read"} in statuses
    assert {"stage": "thinking", "label": "Thinking…"} in statuses
    assert not any(
        "code.read" in str(payload.get("text", ""))
        for event_type, payload in emitted
        if event_type == "turn.token"
    )
    assert answer == "Read 4 messages."
    # The tool-call JSON is not what she finally says.
    assert "code.read" not in answer
    # The assistant's request and the tool result are both in the transcript.
    assert provider.last_messages[-2].role == "assistant"
    assert "Tool `code.read` result" in provider.last_messages[-1].content


def test_unknown_tool_is_reported_not_raised() -> None:

    try:
        get("code.nope")
    except KeyError:
        pass
    else:
        pytest.fail("unknown tool should not be registered")
    assert all("code.nope" != t.name for t in all_tools())


def test_avatar_tool_changes_outfit(monkeypatch) -> None:
    import asyncio

    from hera.events import bus

    memory = _memory_with_user()
    monkeypatch.setattr("hera.state.get_memory", lambda: memory)
    bus.open_session("ses_avatar")

    async def run():
        return await run_tool(
            "avatar.set",
            {"outfit": "red-dress", "pose": "wave", "emotion": "happy", "session_id": "ses_avatar", "agent": "hera"},
            memory,
        )

    out = asyncio.run(run())
    assert out["status"] == "ok"
    assert memory.meta_get("outfit_override") == "red-dress"
    assert memory.meta_get("mood:hera") == "happy"


def test_mood_detector() -> None:
    from hera.mood import detect

    assert detect("I'm so happy today!") == "happy"
    assert detect("That was a rough day") == "sad"
    assert detect("I'm curious how that works") == "curious"
    assert detect("The weather is mild") == "calm"
