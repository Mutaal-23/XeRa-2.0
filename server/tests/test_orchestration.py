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


def test_hera_plan_includes_facts_and_recall() -> None:
    m = _memory_with_user()
    plan = build_plan(question="what did we decide about images", persona=persona, memory=m)
    assert plan.agent == "hera"
    assert "What you know about the user" in plan.system
    assert "city: Lahore" in plan.system
    assert "Relevant memory" in plan.user


def test_intern_plan_leaks_nothing_personal() -> None:
    m = _memory_with_user()
    plan = build_plan(
        question="explain this code", persona=persona, memory=m, agent="forge"
    )
    assert "What you know about the user" not in plan.system
    assert "Lahore" not in plan.system
    assert "Relevant memory" not in plan.user


def test_xeno_plan_gets_recall_but_not_facts() -> None:
    m = _memory_with_user()
    plan = build_plan(
        question="what did we decide about images", persona=persona, memory=m, agent="xeno"
    )
    assert "What you know about the user" not in plan.system
    assert "Relevant memory" in plan.user


def test_run_turn_streams_and_audits() -> None:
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
            model="fake-model",
        )

    answer = asyncio.run(scenario())

    assert answer == "Hello there"
    assert emitted == ["turn.token", "turn.token"]

    outbound = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert outbound["ok"] == 1
    assert outbound["answer_chars"] == len("Hello there")
    assert outbound["model"] == "fake-model"

    journal = m.conn.execute("SELECT * FROM journal ORDER BY id DESC").fetchone()
    assert "hi" in journal["entry"]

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
                model="fake-model",
            )
        except RuntimeError:
            pass

    asyncio.run(scenario())
    outbound = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert outbound["ok"] == 0
    assert outbound["answer_chars"] == len("partial")


def test_new_turn_id_is_unique() -> None:
    assert new_turn_id() != new_turn_id()
