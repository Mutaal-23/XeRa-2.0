from hera.memory import MemoryStore
from hera.orchestration import build_plan, new_turn_id, run_turn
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
    plan = build_plan(
        question="what did we decide about images", persona=persona, memory=m, agent="xeno"
    )
    assert "What you know about the user" not in _system(plan)
    assert "Relevant memory" in _user(plan)


def test_history_is_injected_in_order() -> None:
    m = _memory_with_user()
    history = [("user", "hi"), ("assistant", "hey"), ("user", "what's up")]
    plan = build_plan(question="again", persona=persona, memory=m, history=history)
    roles = [msg.role for msg in plan.messages]
    assert roles == ["system", "user", "assistant", "user", "user"]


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
            plan=plan, deltas=deltas(), memory=m, emit=emit, question="hi",
            model="fake-model", session_id="ses_1",
        )

    answer = asyncio.run(scenario())

    assert answer == "Hello there"
    assert emitted == ["turn.token", "turn.token"]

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
                plan=plan, deltas=deltas(), memory=m, emit=emit, question="hi",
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
