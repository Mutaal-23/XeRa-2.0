from hera.memory import MemoryStore


def store() -> MemoryStore:
    return MemoryStore(":memory:")


def test_alias_merge_at_read_time() -> None:
    m = store()
    eid = m.add_entity("person:mutaal", "person")
    m.add_alias(eid, "user")
    m.add_alias(eid, "Mutaal")

    assert m.resolve("user") == eid
    assert m.resolve("Mutaal") == eid
    assert m.resolve("person:mutaal") == eid
    assert m.resolve("stranger") is None
    assert set(m.aliases_of(eid)) == {"Mutaal", "user"}


def test_facts_are_retired_not_edited() -> None:
    m = store()
    eid = m.add_entity("user")
    first = m.add_fact(eid, "city", "Lahore")
    m.retire_fact(first)
    second = m.add_fact(eid, "city", "Islamabad")

    facts = m.current_facts(eid)
    assert [f.value for f in facts] == ["Islamabad"]
    # The history is still inspectable.
    rows = m.conn.execute("SELECT value, valid_to FROM facts ORDER BY id").fetchall()
    assert rows[0]["valid_to"] is not None
    assert rows[1]["valid_to"] is None


def test_correct_fact_retires_old_and_writes_new() -> None:
    m = store()
    eid = m.add_entity("user")
    fact_id = m.add_fact(eid, "deadline", "Friday")
    m.correct_fact(fact_id, "Tuesday")
    assert [f.value for f in m.current_facts(eid)] == ["Tuesday"]


def test_profile_resolves_through_alias() -> None:
    m = store()
    eid = m.add_entity("person:mutaal")
    m.add_alias(eid, "user")
    m.add_fact(eid, "allergy", "peanuts", source="explicit")
    assert [f.attribute for f in m.profile("user")] == ["allergy"]


def test_recall_finds_relevant_and_skips_echo() -> None:
    m = store()
    m.journal_add("We decided to use Cloudflare for images.")
    m.journal_add("Mutaal asked what we decided about images.")
    # This entry contains the question itself — it is her echo and must not
    # come back as evidence.
    m.journal_add("what did we decide about images")
    m.journal_add("Mutaal mentioned his sister is visiting.")

    hits = m.recall("what did we decide about images")
    assert any("Cloudflare" in h for h in hits)
    assert all("what did we decide about images" not in h for h in hits)


def test_outbound_record_hashes_question() -> None:
    m = store()
    m.outbound_record(
        lane="hera", agent="hera", model="deepseek-v4.1-flash",
        question="hi", answer_chars=2, ok=True, seconds=0.1,
    )
    row = m.conn.execute("SELECT * FROM outbound").fetchone()
    assert row["ok"] == 1
    assert len(row["question_sha"]) == 64


def test_audit_chain_verifies() -> None:
    m = store()
    m.audit_append("hera", "fact.add", "city=Lahore")
    m.audit_append("hera", "fact.correct", "city=Islamabad")
    assert m.verify_audit_chain() is True


def test_audit_chain_detects_tampering() -> None:
    m = store()
    m.audit_append("hera", "fact.add", "city=Lahore")
    m.conn.execute("UPDATE audit SET subject = 'city=Karachi' WHERE id = 1")
    m.conn.commit()
    assert m.verify_audit_chain() is False


def test_recent_messages_returns_chronological_and_scoped() -> None:
    m = store()
    m.message_add("s1", "user", "user", "hi")
    m.message_add("s1", "hera", "assistant", "hey")
    m.message_add("s1", "xeno", "assistant", "stack trace done")  # other agent
    m.message_add("s1", "user", "user", "thanks")

    hera = m.recent_messages("s1", agent="hera")
    assert hera == [("user", "hi"), ("assistant", "hey"), ("user", "thanks")]

    xeno = m.recent_messages("s1", agent="xeno")
    assert xeno == [("user", "hi"), ("assistant", "stack trace done"), ("user", "thanks")]


def test_recent_messages_trims_to_limit_and_chars() -> None:
    m = store()
    for i in range(25):
        m.message_add("s1", "user", "user", f"msg-{i}")
    rows = m.recent_messages("s1", limit=5, agent="hera")
    assert [content for _, content in rows] == [f"msg-{i}" for i in range(20, 25)]

    m.message_add("s1", "user", "user", "x" * 5000)
    assert len(m.recent_messages("s1", limit=1, agent="hera")[0][1]) == 2000
