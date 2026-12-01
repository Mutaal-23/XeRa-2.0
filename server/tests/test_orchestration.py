from hera.memory import MemoryStore
from hera.orchestration import build_plan, new_turn_id, run_turn, tool_status
from hera.persona import Mode, load_persona

persona = load_persona()


def _memory_with_user() -> MemoryStore:
    m = MemoryStore(":memory:")
    eid = m.add_entity("person:mutaal")
    m.add_alias(eid, "user")
    m.add_fact(eid, "city", "Lahore")
    m.journal_add("We settled on Cloudflare for images.")
    return m


def _system(plan) -> str:
    return plan.messages[0].content


def _user(plan) -> str:
    return plan.messages[-1].content


def test_hera_plan_includes_facts_and_recall() -> None:
    m = _memory_with_user()
    plan = build_plan(question="what did we decide about images", persona=persona, memory=m)
    assert plan.agent == "hera"
    assert "What you know about the user" in _system(plan)
    assert "city: Lahore" in _system(plan)
    assert "Relevant memory" in _user(plan)
    assert "Current owner-local time:" in _system(plan)
    assert "avatar.selfie" in _system(plan)
    assert "always-on Oracle VM" in _system(plan)
    assert "Never tell the owner to restart a Piper service on their laptop" in _system(plan)


def test_intern_plan_leaks_nothing_personal() -> None:
    m = _memory_with_user()
    plan = build_plan(
        question="explain this code", persona=persona, memory=m, agent="forge"
    )
    assert "What you know about the user" not in _system(plan)
    assert "Lahore" not in _system(plan)
    assert "Relevant memory" not in _user(plan)


def test_xeno_plan_gets_recall_but_not_facts() -> None:
    m = _memory_with_user()
    m.journal_add("Xeno noted the images endpoint is ready.", agent_id="xeno")
    plan = build_plan(
        question="what did we decide about images", persona=persona, memory=m, agent="xeno"
    )
    assert "What you know about the user" not in _system(plan)
    assert "Relevant memory" in _user(plan)
    assert "Cloudflare" not in _user(plan)


def test_history_is_injected_in_order() -> None:
    m = _memory_with_user()
    history = [("user", "hi"), ("assistant", "hey"), ("user", "what's up")]
    plan = build_plan(question="again", persona=persona, memory=m, history=history)
    roles = [msg.role for msg in plan.messages]
    assert roles == ["system", "user", "assistant", "user", "user"]


def test_previous_session_context_is_injected_only_for_hera() -> None:
    m = _memory_with_user()
    context = "Previous session (2026-11-27):\n- You: I chose the blue dress."
    hera = build_plan(
        question="what did I choose", persona=persona, memory=m, previous_session=context
    )
    xeno = build_plan(
        question="what did I choose", persona=persona, memory=m, agent="xeno",
        previous_session=context,
    )
    assert context in _system(hera)
    assert context not in _system(xeno)


def test_precomputed_recall_bypasses_storage_recall(monkeypatch) -> None:
    m = _memory_with_user()
    monkeypatch.setattr(m, "recall", lambda *args, **kwargs: ["storage recall"])
    plan = build_plan(
        question="what did we choose",
        persona=persona,
        memory=m,
        recalled=["hybrid recall"],
    )
    assert "hybrid recall" in _user(plan)
    assert "storage recall" not in _user(plan)


def test_explicit_selfie_request_forces_tool_call() -> None:
    plan = build_plan(
        question="i wonder how you'd look in naruto's suit can u get me a picture of u wearing it lol",
        persona=persona,
        memory=_memory_with_user(),
    )
    system = _system(plan)
    assert "entire response must be only this JSON tool call" in system
    assert '{"tool": "avatar.selfie", "args": {"outfit": "naruto\'s suit"}}' in system


def test_tool_catalog_is_always_injected_and_schemas_only_for_actions() -> None:
    """A turn that cannot see the tools answers "I can't" even when it can."""
    from hera.tools import register_builtin

    register_builtin()
    m = _memory_with_user()
    casual = build_plan(question="what is an image?", persona=persona, memory=m)
    action = build_plan(question="wear your red dress", persona=persona, memory=m)
    casual_system = _system(casual)
    action_system = _system(action)
    # The catalog itself is always present...
    assert "## Tools" in casual_system
    assert "browser.tabs" in casual_system or "avatar.set" in casual_system
    # ...but the argument schemas only when the request looks tool-shaped.
    assert "permissions:" not in casual_system
    assert "permissions:" in action_system


def test_intern_plan_drops_history() -> None:
    m = _memory_with_user()
    history = [("user", "hi"), ("assistant", "hey")]
    plan = build_plan(question="code", persona=persona, memory=m, agent="forge", history=history)
    assert [msg.role for msg in plan.messages] == ["system", "user"]


def test_full_scope_trims_history_to_window() -> None:
    m = _memory_with_user()
    history = [("user", f"m{i}") for i in range(30)]
    plan = build_plan(question="now", persona=persona, memory=m, history=history)
    # system + 20 kept + current user
    assert len(plan.messages) == 22
    assert plan.messages[1].content == "m10"  # oldest kept


def test_run_turn_streams_records_and_audits() -> None:
    import asyncio

    m = _memory_with_user()
    emitted: list[str] = []

    async def emit(event_type: str, payload: dict) -> None:
        emitted.append(event_type)

    async def deltas():
        for chunk in ["Hello", " there"]:
            yield chunk

    async def scenario() -> str:
        plan = build_plan(question="hi", persona=persona, memory=m)
        return await run_turn(
            plan=plan, make_deltas=lambda _messages: deltas(), memory=m,
            emit=emit, question="hi",
            model="fake-model", session_id="ses_1",
        )

    answer = asyncio.run(scenario())

    assert answer == "Hello there"
    assert [e for e in emitted if e == "turn.token"] == ["turn.token", "turn.token"]
    assert "emotion.changed" in emitted

    outbound = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert outbound["ok"] == 1
    assert outbound["answer_chars"] == len("Hello there")
    assert outbound["model"] == "fake-model"

    messages = m.recent_messages("ses_1", agent="hera")
    assert messages == [("user", "hi"), ("assistant", "Hello there")]

    assert m.verify_audit_chain() is True


def test_run_turn_records_failure_as_not_ok() -> None:
    import asyncio

    m = _memory_with_user()

    async def emit(event_type: str, payload: dict) -> None:
        return None

    async def deltas():
        yield "partial"
        raise RuntimeError("boom")

    async def scenario() -> None:
        plan = build_plan(question="hi", persona=persona, memory=m)
        try:
            await run_turn(
                plan=plan, make_deltas=lambda _messages: deltas(), memory=m,
                emit=emit, question="hi",
                model="fake-model", session_id="ses_2",
            )
        except RuntimeError:
            pass

    asyncio.run(scenario())
    outbound = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert outbound["ok"] == 0
    assert outbound["answer_chars"] == len("partial")
    # The user's message is still recorded, and the partial answer too.
    assert m.recent_messages("ses_2", agent="hera") == [
        ("user", "hi"),
        ("assistant", "partial"),
    ]


def test_new_turn_id_is_unique() -> None:
    assert new_turn_id() != new_turn_id()


def test_tool_status_labels_are_human_readable() -> None:
    assert tool_status("web.search") == ("web_search", "Checking the web…")
    assert tool_status("avatar.selfie") == ("image_generate", "Generating your image…")
    assert tool_status("code.run") == ("tool_run", "Running diagnostics…")


def test_image_tool_emits_generated_media_event(monkeypatch) -> None:
    import asyncio

    memory = _memory_with_user()
    emitted = []

    async def emit(event_type, payload):
        emitted.append((event_type, payload))

    async def fake_tool(name, args, memory):
        return {
            "status": "ok",
            "text": "Generated Hera selfie: /api/v1/media/abc",
            "media": {
                "id": "abc",
                "url": "/api/v1/media/abc",
                "alt": "Hera in a green dress",
                "media_type": "image/png",
            },
        }

    class Provider:
        rounds = 0

        async def deltas(self, messages):
            self.rounds += 1
            if self.rounds == 1:
                yield '{"tool":"avatar.selfie","args":{"outfit":"green-dress"}}'
            else:
                yield "Here you are."

    monkeypatch.setattr("hera.orchestration.run_tool", fake_tool)
    plan = build_plan(question="take a selfie in a green dress", persona=persona, memory=memory)
    asyncio.run(
        run_turn(
            plan=plan,
            make_deltas=Provider().deltas,
            memory=memory,
            emit=emit,
            question="take a selfie in a green dress",
            model="fake",
            session_id="ses_image",
        )
    )
    images = [payload for event_type, payload in emitted if event_type == "image.generated"]
    assert images == [
        {
            "id": "abc",
            "url": "/api/v1/media/abc",
            "alt": "Hera in a green dress",
            "media_type": "image/png",
        }
    ]


def test_forced_tool_call_skips_model_tool_selection(monkeypatch) -> None:
    import asyncio

    memory = _memory_with_user()
    seen = []

    async def fake_tool(name, args, memory):
        seen.append(name)
        return {"status": "ok", "text": "Generated image"}

    class Provider:
        calls = 0

        async def deltas(self, messages):
            self.calls += 1
            yield "Here you are."

    provider = Provider()
    monkeypatch.setattr("hera.orchestration.run_tool", fake_tool)
    plan = build_plan(question="selfie", persona=persona, memory=memory)
    asyncio.run(
        run_turn(
            plan=plan,
            make_deltas=provider.deltas,
            memory=memory,
            emit=lambda event, payload: asyncio.sleep(0),
            question="selfie",
            model="fake",
            session_id="ses_forced",
            forced_tool_call={"tool": "avatar.selfie", "args": {"outfit": "blue hoodie"}},
        )
    )
    assert seen == ["avatar.selfie"]
    assert provider.calls == 1  # only the follow-up answer uses the model


def test_brain_plan_omits_persona() -> None:
    m = _memory_with_user()
    plan = build_plan(question="explain", persona=persona, memory=m, kind="brain")
    sys = _system(plan)
    assert "Your voice:" not in sys
    assert "You are Hera" not in sys
    # Facts are still available to the brain.
    assert "city: Lahore" in sys


def test_brain_plan_trims_history_to_six() -> None:
    m = _memory_with_user()
    history = [("user", f"m{i}") for i in range(30)]
    plan = build_plan(question="now", persona=persona, memory=m, history=history, kind="brain")
    assert len(plan.messages) == 8  # system + 6 kept + current user


def test_voice_plan_injects_brief() -> None:
    m = _memory_with_user()
    plan = build_plan(question="q", persona=persona, memory=m, kind="voice", brief="FACT: 42")
    sys = _system(plan)
    assert "Reasoning brief" in sys
    assert "FACT: 42" in sys
    assert "reproduce any code blocks" in sys


def test_should_consult() -> None:
    from hera.orchestration import should_consult

    # Work answers straight from the brain; a spoken handoff would only delay it.
    assert should_consult(agent="hera", mode=Mode.WORK, reasoning="low") is False
    assert should_consult(agent="hera", mode=Mode.NORMAL, reasoning="high") is True
    assert should_consult(agent="hera", mode=Mode.GENTLE, reasoning="low") is False
    assert should_consult(agent="xeno", mode=Mode.WORK, reasoning="high") is False


def test_brain_brief_target_is_fuller_but_bounded() -> None:
    from hera.orchestration import _BRAIN_BRIEF_NOTE

    # The 160-word target fits inside the unchanged 320-token brief cap.
    assert "120 words" in _BRAIN_BRIEF_NOTE
    assert "Start with the answer" in _BRAIN_BRIEF_NOTE


def test_normal_explain_request_stays_on_the_single_call_voice_path() -> None:
    from hera.classify import detect_mode, detect_reasoning
    from hera.orchestration import resolve_routing

    # Measured baseline prompt: voice-only was ~1.3s faster to first token than
    # the consult path. It must not start consulting just because it asks for
    # detail; the persona length target carries the fuller answer instead.
    prompt = "Explain how my XeRa setup works in two short paragraphs, with concrete details."
    assert detect_mode(prompt) is Mode.NORMAL
    assert detect_reasoning(prompt) == "low"
    r = resolve_routing(
        mode=Mode.NORMAL, reasoning="low", route="auto",
        brain_ready=True, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("voice", False)


def test_resolve_routing_auto_and_fallbacks() -> None:
    from hera.orchestration import resolve_routing

    r = resolve_routing(
        mode=Mode.GENTLE, reasoning="low", route="auto",
        brain_ready=True, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("voice", False)

    r = resolve_routing(
        mode=Mode.WORK, reasoning="low", route="auto",
        brain_ready=True, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("brain", False)

    r = resolve_routing(
        mode=Mode.NORMAL, reasoning="high", route="auto",
        brain_ready=True, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("consult", False)

    r = resolve_routing(
        mode=Mode.WORK, reasoning="low", route="auto",
        brain_ready=True, voice_ready=False,
    )
    assert (r.action, r.degraded) == ("brain", False)

    r = resolve_routing(
        mode=Mode.WORK, reasoning="low", route="auto",
        brain_ready=False, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("voice", True)

    r = resolve_routing(
        mode=Mode.NORMAL, reasoning="low", route="brain",
        brain_ready=True, voice_ready=True,
    )
    assert (r.action, r.degraded) == ("brain", False)

    r = resolve_routing(
        mode=Mode.NORMAL, reasoning="low", route="auto",
        brain_ready=False, voice_ready=False,
    )
    assert r.action == "none"


def test_record_brief_is_not_journalled_or_messaged() -> None:
    from hera.orchestration import record_brief

    m = _memory_with_user()
    record_brief(
        memory=m, question="q", brief="SECRET DRAFT", model="brain-model",
        ok=True, seconds=1.0,
    )

    assert m.recent_messages("ses_1", agent="hera") == []
    rows = m.conn.execute("SELECT entry FROM journal").fetchall()
    assert not any("SECRET DRAFT" in r["entry"] for r in rows)

    outbound = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert outbound["lane"] == "hera-brain"
    assert outbound["answer_chars"] == len("SECRET DRAFT")
    assert m.verify_audit_chain() is True


def test_concise_brain_plan_adds_brief_note() -> None:
    plan = build_plan(
        question="explain WAL",
        persona=persona,
        memory=_memory_with_user(),
        kind="brain",
        concise=True,
    )
    system = _system(plan)
    assert "brief another model will speak" in system
    assert "Do not roleplay" in system


def test_voice_plan_is_unchanged_by_concise_flag() -> None:
    plan = build_plan(
        question="hello",
        persona=persona,
        memory=_memory_with_user(),
        kind="voice",
    )
    assert "brief another model will speak" not in _system(plan)
