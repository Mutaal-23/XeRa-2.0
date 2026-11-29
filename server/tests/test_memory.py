import sqlite3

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
    m.add_fact(eid, "city", "Islamabad")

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


def test_recall_finds_relevant_and_keeps_repeated_questions() -> None:
    m = store()
    m.journal_add("We decided to use Cloudflare for images.")
    m.journal_add("what did we decide about images — Cloudflare.")
    m.journal_add("Mutaal mentioned his sister is visiting.")

    hits = m.recall("what did we decide about images")
    assert any("Cloudflare" in h for h in hits)
    assert all(h.startswith("[") for h in hits)
    assert any("what did we decide about images" in h for h in hits)


def test_recall_is_scoped_by_agent() -> None:
    m = store()
    m.journal_add("Hera remembered the blue dress.", agent_id="hera")
    m.journal_add("Xeno remembered the deploy port.", agent_id="xeno")

    assert "blue dress" in " ".join(m.recall("dress", agent_id="hera"))
    assert "deploy port" not in " ".join(m.recall("dress", agent_id="hera"))
    assert "deploy port" in " ".join(m.recall("deploy", agent_id="xeno"))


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


def test_set_current_fact_retires_conflicts_and_deduplicates() -> None:
    m = store()
    entity = m.ensure_entity("user")
    first, changed = m.set_current_fact(entity, "City", "Lahore")
    assert changed is True
    same, changed = m.set_current_fact(entity, "city", "Lahore")
    assert changed is False
    assert same == first
    second, changed = m.set_current_fact(entity, "city", "Islamabad")
    assert changed is True
    assert [fact.value for fact in m.current_facts(entity)] == ["Islamabad"]
    rows = m.conn.execute("SELECT id, valid_to FROM facts ORDER BY id").fetchall()
    assert rows[0]["valid_to"] is not None
    assert rows[1]["id"] == second and rows[1]["valid_to"] is None


def test_previous_session_context_is_dated_and_excludes_current_and_future() -> None:
    m = store()
    m.message_add("old", "user", "user", "Yesterday I chose the blue dress.")
    m.message_add("old", "hera", "assistant", "Noted.")
    m.message_add("current", "user", "user", "What did I choose?")
    m.message_add("future", "user", "user", "This belongs to a later chat.")

    context = m.previous_session_context("current")
    assert context is not None
    assert "Previous session (" in context
    assert "blue dress" in context
    assert "later chat" not in context


def test_conversation_returns_newest_messages_when_limited() -> None:
    m = store()
    for index in range(405):
        m.message_add("long", "user", "user", f"msg-{index}")
    rows = m.conversation("long", limit=400)
    assert len(rows) == 400
    assert rows[0]["content"] == "msg-5"
    assert rows[-1]["content"] == "msg-404"


def test_recall_candidates_and_mark_recalled() -> None:
    m = store()
    journal_id = m.journal_add("alpha memory", importance=0.9)
    candidates = m.fts_candidates("alpha", limit=5)
    assert candidates[0].journal_id == journal_id
    assert candidates[0].importance == 0.9
    assert candidates[0].fts_score is not None
    m.mark_recalled([journal_id])
    assert m.fts_candidates("alpha")[0].recall_count == 1


def test_embedding_candidates_skip_malformed_and_wrong_dimensions() -> None:
    m = store()
    good = m.journal_add("good vector")
    bad_json = m.journal_add("bad json")
    wrong_dim = m.journal_add("wrong dimension")
    m.embedding_put(good, "fake", [1.0, 0.0])
    m.conn.execute(
        "INSERT INTO journal_embeddings (journal_id, model, vector) VALUES (?, 'fake', ?)",
        (bad_json, "not-json"),
    )
    m.embedding_put(wrong_dim, "fake", [1.0])
    candidates = m.embedding_candidates([1.0, 0.0], "fake", k=10, min_score=0.0)
    assert [candidate.journal_id for candidate in candidates] == [good]


def test_old_journal_schema_is_migrated_without_data_loss(tmp_path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE journal (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "agent_id TEXT NOT NULL DEFAULT 'hera', entry TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute("INSERT INTO journal (entry) VALUES ('explicit memory: rubber duck')")
    conn.commit()
    conn.close()

    memory = MemoryStore(path)
    columns = {row["name"] for row in memory.conn.execute("PRAGMA table_info(journal)")}
    assert {"importance", "recall_count"} <= columns
    row = memory.conn.execute("SELECT entry, importance, recall_count FROM journal").fetchone()
    assert row["entry"] == "explicit memory: rubber duck"
    assert row["importance"] == 1.0
    assert row["recall_count"] == 0


def test_set_current_fact_will_not_retire_a_stronger_fact() -> None:
    m = store()
    entity = m.ensure_entity("user")
    explicit = m.add_fact(entity, "city", "Lahore", source="explicit", confidence=1.0)

    kept, changed = m.set_current_fact(entity, "city", "Karachi", source="nightly", confidence=0.7)

    assert changed is False
    assert kept == explicit
    assert [(fact.id, fact.value) for fact in m.current_facts(entity)] == [(explicit, "Lahore")]


def test_set_current_fact_retires_a_weaker_fact() -> None:
    m = store()
    entity = m.ensure_entity("user")
    weak = m.add_fact(entity, "city", "Lahore", source="nightly", confidence=0.5)

    new_id, changed = m.set_current_fact(entity, "city", "Karachi", source="explicit")

    assert changed is True and new_id != weak
    assert [fact.value for fact in m.current_facts(entity)] == ["Karachi"]


def test_concurrent_audit_appends_keep_one_chain(tmp_path) -> None:
    import threading

    path = tmp_path / "audit.db"
    memory = MemoryStore(path)
    errors: list[BaseException] = []

    def worker(tag: str) -> None:
        try:
            for index in range(25):
                memory.audit_append("tester", "fact.add", f"{tag}-{index}")
        except BaseException as exc:  # noqa: BLE001 - the assertion reports it
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert memory.verify_audit_chain() is True
    total = memory.conn.execute("SELECT COUNT(*) AS n FROM audit").fetchone()["n"]
    assert total == 150


def test_concurrent_fact_replacement_leaves_exactly_one_current_fact(tmp_path) -> None:
    import threading

    memory = MemoryStore(tmp_path / "facts.db")
    entity = memory.ensure_entity("user")
    errors: list[BaseException] = []

    def worker(tag: str) -> None:
        try:
            for index in range(15):
                memory.set_current_fact(entity, "city", f"{tag}-{index}")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    current = memory.current_facts(entity)
    assert len(current) == 1
    history = memory.conn.execute("SELECT valid_to FROM facts ORDER BY id").fetchall()
    assert sum(1 for row in history if row["valid_to"] is None) == 1


def test_old_journal_rows_get_an_fts_backfill(tmp_path) -> None:
    path = tmp_path / "backfill.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE journal (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "agent_id TEXT NOT NULL DEFAULT 'hera', entry TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute("INSERT INTO journal (entry) VALUES ('the attic key is blue')")
    conn.commit()
    conn.close()

    memory = MemoryStore(path)
    # The FTS row exists after migration, so keyword recall finds old rows.
    assert memory.fts_candidates("attic") != []
    assert memory.recall("attic")[0].endswith("the attic key is blue")
    # And it is not duplicated when the database is opened again.
    again = MemoryStore(path)
    again.close()
    memory.close()
    reopened = MemoryStore(path)
    hits = reopened.conn.execute(
        "SELECT COUNT(*) AS n FROM journal_fts WHERE rowid = 1"
    ).fetchone()["n"]
    assert hits == 1
    assert reopened.fts_candidates("attic") != []


def test_migration_is_idempotent_and_backfills_document_titles(tmp_path) -> None:
    path = tmp_path / "docs.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE documents (id TEXT PRIMARY KEY, filename TEXT NOT NULL, "
        "agent TEXT NOT NULL DEFAULT 'hera', "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute("INSERT INTO documents (id, filename) VALUES ('abc', 'old-notes.txt')")
    conn.commit()
    conn.close()

    first = MemoryStore(path)
    assert first.document_get("abc")["title"] == "old notes"
    first.close()
    second = MemoryStore(path)
    assert second.document_get("abc")["title"] == "old notes"
    second.close()
    third = MemoryStore(path)
    assert third.document_get("abc")["title"] == "old notes"


def test_delete_fact_removes_history_and_journal_entry() -> None:
    m = store()
    entity = m.ensure_entity("user")
    fact_id = m.add_fact(entity, "city", "Lahore")
    assert m.delete_fact(fact_id) is True
    assert m.delete_fact(fact_id) is False
    assert m.current_facts(entity) == []

    journal_id = m.journal_add("a private note about Lahore")
    m.embedding_put(journal_id, "fake", [1.0, 0.0])
    assert m.journal_delete(journal_id) is True
    assert m.journal_delete(journal_id) is False
    assert m.fts_candidates("Lahore") == []
    assert m.conn.execute("SELECT COUNT(*) AS n FROM journal_embeddings").fetchone()["n"] == 0


def test_delete_chat_and_message() -> None:
    m = store()
    first = m.message_add("s1", "user", "user", "hello")
    m.message_add("s1", "hera", "assistant", "hi")
    m.message_add("s2", "user", "user", "other")

    assert m.delete_message(first) is True
    assert m.delete_message(first) is False
    assert [row["content"] for row in m.conversation("s1")] == ["hi"]

    assert m.delete_chat("s1") == 1
    assert m.conversation("s1") == []
    assert m.delete_chat("s1") == 0
    assert [row["content"] for row in m.conversation("s2")] == ["other"]


def test_export_owner_includes_history_and_skips_scratch_rows() -> None:
    m = store()
    entity = m.ensure_entity("user")
    m.add_fact(entity, "city", "Lahore")
    m.journal_add("user: I live in Lahore", agent_id="hera")
    m.journal_add("forge: scratch debugging notes", agent_id="forge")
    m.message_add("s1", "user", "user", "hello")
    m.document_create("notes.txt", ["a note"], title="Notes")

    data = m.export_owner(include_chats=True)
    assert [fact["value"] for fact in data["facts"]] == ["Lahore"]
    assert [entry["entry"] for entry in data["journal"]] == ["user: I live in Lahore"]
    assert data["documents"][0]["title"] == "Notes"
    assert data["chats"][0]["messages"][0]["content"] == "hello"
    assert data["scratch_agents_excluded"]


def test_export_owner_is_bounded_and_optional_chats() -> None:
    m = store()
    for index in range(20):
        m.journal_add(f"note {index}")
    data = m.export_owner(journal_limit=5)
    assert len(data["journal"]) == 5
    assert [entry["entry"] for entry in data["journal"]] == [f"note {i}" for i in range(15, 20)]
    assert "chats" not in data


def test_journal_compact_keeps_durable_rows_and_unmined_rows() -> None:
    m = store()
    m.meta_set("extract_cursor", "2")
    old_fact_row = m.journal_add("old chit chat")
    m.conn.execute(
        "UPDATE journal SET created_at = datetime('now', '-120 days') WHERE id = ?",
        (old_fact_row,),
    )
    m.conn.commit()
    explicit = m.journal_add("explicit memory: my sister is called Ada", importance=1.0)
    unmined = m.journal_add("user: my new address is 5 Main Street")
    m.conn.execute(
        "UPDATE journal SET created_at = datetime('now', '-120 days') WHERE id = ?",
        (unmined,),
    )
    m.conn.commit()

    plan = m.journal_compact(keep_days=90, keep_recent=0, dry_run=True)
    assert plan["candidates"] >= 1
    assert plan["deleted"] == 0
    assert m.conn.execute("SELECT COUNT(*) AS n FROM journal").fetchone()["n"] == 3

    result = m.journal_compact(keep_days=90, keep_recent=0, dry_run=False)
    remaining = {row["id"] for row in m.conn.execute("SELECT id FROM journal")}
    assert result["deleted"] >= 1
    assert old_fact_row not in remaining
    assert explicit in remaining  # durable explicit memory
    assert unmined in remaining  # past the extractor cursor
    assert m.fts_candidates("chit") == []


def test_journal_compact_keeps_the_newest_rows() -> None:
    m = store()
    m.meta_set("extract_cursor", "999")
    older = m.journal_add("older entry")
    m.conn.execute(
        "UPDATE journal SET created_at = datetime('now', '-400 days') WHERE id = ?",
        (older,),
    )
    m.conn.commit()
    newest = m.journal_add("newest entry")

    protected = m.journal_compact(keep_days=30, keep_recent=1, dry_run=False)
    remaining = {row["id"] for row in m.conn.execute("SELECT id FROM journal")}
    assert protected["deleted"] == 1
    assert remaining == {newest}
    assert older not in remaining


def test_journal_compact_can_scope_to_agents_and_never_touches_facts() -> None:
    m = store()
    entity = m.ensure_entity("user")
    m.add_fact(entity, "city", "Lahore")
    m.meta_set("extract_cursor", "999")
    hera_row = m.journal_add("hera chatter")
    forge_row = m.journal_add("forge chatter", agent_id="forge")
    m.conn.execute("UPDATE journal SET created_at = datetime('now', '-400 days')")
    m.conn.commit()

    result = m.journal_compact(
        keep_days=1, keep_recent=0, agent_ids=["forge"], dry_run=False
    )
    remaining = {row["id"] for row in m.conn.execute("SELECT id FROM journal")}
    assert result["deleted"] == 1
    assert remaining == {hera_row}
    assert forge_row not in remaining
    assert [fact.value for fact in m.current_facts(entity)] == ["Lahore"]
