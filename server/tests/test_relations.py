import sqlite3

import pytest

from hera.memory import MemoryStore, scratch_agent_ids


def store() -> MemoryStore:
    memory = MemoryStore(":memory:")
    memory.ensure_entity("user")
    memory.ensure_entity("Ayesha")
    return memory


def test_add_relation_normalises_and_deduplicates() -> None:
    memory = store()
    first, changed = memory.add_relation(
        "user", "Ayesha", "Sister Of", attributes={"Since": " 2019 "}, confidence=0.9
    )
    assert changed is True

    again, changed = memory.add_relation(
        "user", "Ayesha", "sister of", attributes={"since": "2019"}, confidence=0.9
    )
    assert (again, changed) == (first, False)

    rows = memory.relations_list()
    assert len(rows) == 1
    assert rows[0]["source"] == "user"
    assert rows[0]["target"] == "Ayesha"
    assert rows[0]["relation_type"] == "sister_of"
    assert rows[0]["attributes"] == {"since": "2019"}
    assert rows[0]["agent_id"] == "hera"


def test_unknown_entities_are_not_invented() -> None:
    memory = store()
    with pytest.raises(KeyError):
        memory.add_relation("user", "Nobody", "knows")
    assert memory.resolve("Nobody") is None
    assert memory.relations_list(entity="Nobody") == []


def test_self_relation_is_rejected() -> None:
    memory = store()
    with pytest.raises(ValueError):
        memory.add_relation("user", "user", "self")


def test_weaker_claim_is_ignored_and_stronger_retires_it() -> None:
    memory = store()
    weak, _ = memory.add_relation(
        "user", "Ayesha", "sister_of", confidence=0.4, origin="nightly"
    )
    same, changed = memory.add_relation(
        "user", "Ayesha", "sister_of", attributes={"since": "2020"}, confidence=0.3
    )
    assert (same, changed) == (weak, False)

    # A stronger identical claim upgrades in place instead of duplicating.
    upgraded, changed = memory.add_relation(
        "user", "Ayesha", "sister_of", confidence=0.6
    )
    assert (upgraded, changed) == (weak, True)
    assert memory.get_relation(weak)["confidence"] == 0.6

    strong, changed = memory.add_relation(
        "user", "Ayesha", "sister_of", attributes={"since": "2020"}, confidence=0.95
    )
    assert changed is True
    assert strong != weak

    current = memory.relations_list()
    assert [row["id"] for row in current] == [strong]
    history = memory.relations_list(include_retired=True)
    assert {row["id"] for row in history} == {weak, strong}
    assert next(row for row in history if row["id"] == weak)["retired"] is True


def test_equal_confidence_conflict_keeps_the_first_claim() -> None:
    memory = store()
    first, _ = memory.add_relation(
        "user", "Ayesha", "sister_of", attributes={"since": "2019"}, confidence=0.8
    )
    same, changed = memory.add_relation(
        "user", "Ayesha", "sister_of", attributes={"since": "2021"}, confidence=0.8
    )
    assert (same, changed) == (first, False)
    assert memory.get_relation(first)["attributes"] == {"since": "2019"}


def test_retiring_a_relation_keeps_history_but_hides_it() -> None:
    memory = store()
    relation_id, _ = memory.add_relation("user", "Ayesha", "sister_of")
    assert memory.retire_relation(relation_id) is True
    assert memory.retire_relation(relation_id) is False

    assert memory.relations_list() == []
    retired = memory.relations_list(include_retired=True)
    assert retired[0]["retired"] is True
    assert retired[0]["valid_to"] is not None

    # The unique current-edge index is free again, so the claim can be restated.
    restated, changed = memory.add_relation("user", "Ayesha", "sister_of")
    assert changed is True
    assert restated != relation_id


def test_delete_relation_removes_history_too() -> None:
    memory = store()
    relation_id, _ = memory.add_relation("user", "Ayesha", "sister_of")
    assert memory.delete_relation(relation_id) is True
    assert memory.delete_relation(relation_id) is False
    assert memory.relations_list(include_retired=True) == []


def test_graph_is_scoped_per_agent() -> None:
    memory = store()
    hera, _ = memory.add_relation("user", "Ayesha", "sister_of", agent_id="hera")
    xeno, _ = memory.add_relation("user", "Ayesha", "coworker_of", agent_id="xeno")

    assert [row["id"] for row in memory.relations_list(agent_id="hera")] == [hera]
    assert [row["id"] for row in memory.relations_list(agent_id="xeno")] == [xeno]

    hera_recall = " ".join(memory.graph_recall("sister Ayesha", agent_id="hera"))
    assert "sister_of" in hera_recall
    assert "coworker_of" not in hera_recall

    # Retiring or deleting is scoped the same way.
    assert memory.retire_relation(xeno, agent_id="hera") is False
    assert memory.delete_relation(xeno, agent_id="hera") is False
    assert memory.get_relation(xeno) is not None


def test_list_filters_direction_type_and_confidence() -> None:
    memory = store()
    memory.ensure_entity("Mutaal")
    memory.add_relation(
        "user", "Ayesha", "sister_of", confidence=0.9, attributes={"since": "2019"}
    )
    memory.add_relation("Ayesha", "Mutaal", "knows", confidence=0.3)

    out = memory.relations_list(entity="user", direction="out")
    assert [row["relation_type"] for row in out] == ["sister_of"]
    incoming = memory.relations_list(entity="Ayesha", direction="in")
    assert [row["relation_type"] for row in incoming] == ["sister_of"]
    both = memory.relations_list(entity="Ayesha", direction="both")
    assert {row["relation_type"] for row in both} == {"sister_of", "knows"}
    assert [row["relation_type"] for row in memory.relations_list(min_confidence=0.5)] == [
        "sister_of"
    ]
    with pytest.raises(ValueError):
        memory.relations_list(direction="sideways")


def test_graph_recall_returns_only_stored_claims() -> None:
    memory = store()
    memory.add_relation(
        "user", "Ayesha", "sister_of", attributes={"since": "2019"}, confidence=0.9
    )

    hits = memory.recall("what do you know about my sister Ayesha")
    assert any("sister_of" in hit for hit in hits)
    assert all("Ayesha" in hit for hit in hits if "sister_of" in hit)
    # The relation type is a stored token, so "my sister" matches the edge.
    assert memory.graph_recall("who is my sister")
    # Unrelated questions never produce a graph claim.
    assert memory.graph_recall("what is the capital of France") == []


def test_deleting_an_entity_cascades_its_relations() -> None:
    memory = store()
    memory.add_relation("user", "Ayesha", "sister_of")
    memory.conn.execute("DELETE FROM entities WHERE name = 'Ayesha'")
    memory.conn.commit()
    assert memory.relations_list(include_retired=True) == []


def test_export_includes_relations_but_not_scratch_agents() -> None:
    memory = store()
    memory.add_relation("user", "Ayesha", "sister_of", agent_id="hera")
    scratch = sorted(scratch_agent_ids())
    if scratch:
        memory.add_relation("user", "Ayesha", "notes_on", agent_id=scratch[0])

    exported = memory.export_owner()
    assert [row["relation_type"] for row in exported["relations"]] == ["sister_of"]
    assert exported["relations"][0]["attributes"] == {}


def test_compaction_purges_only_old_retired_edges() -> None:
    memory = store()
    old, _ = memory.add_relation("user", "Ayesha", "sister_of", confidence=0.9)
    retired, _ = memory.add_relation("user", "Ayesha", "roommate_of")
    memory.retire_relation(retired)
    memory.conn.execute(
        "UPDATE relations SET valid_to = datetime('now', '-400 days') WHERE id = ?",
        (retired,),
    )
    memory.conn.commit()

    preview = memory.relations_compact()
    assert preview["deleted"] == 1
    assert preview["retired"] == 0
    assert len(memory.relations_list(include_retired=True)) == 2

    applied = memory.relations_compact(dry_run=False)
    assert applied["deleted"] == 1
    assert [row["id"] for row in memory.relations_list(include_retired=True)] == [old]


def test_compaction_can_retire_stale_non_explicit_edges() -> None:
    memory = store()
    guess, _ = memory.add_relation(
        "user", "Ayesha", "coworker_of", confidence=0.2, origin="nightly"
    )
    memory.conn.execute(
        "UPDATE relations SET created_at = datetime('now', '-400 days') WHERE id = ?",
        (guess,),
    )
    memory.conn.commit()

    applied = memory.relations_compact(
        stale_confidence=0.4, stale_days=180, dry_run=False
    )
    assert applied["retired"] == 1
    assert memory.relations_list() == []
    assert memory.relations_list(include_retired=True)[0]["id"] == guess


def test_migration_adds_the_relations_table_and_bumps_version(tmp_path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE journal (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "agent_id TEXT NOT NULL DEFAULT 'hera', entry TEXT NOT NULL, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute("INSERT INTO journal (entry) VALUES ('old row')")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', '2')")
    conn.commit()
    conn.close()

    memory = MemoryStore(path)
    tables = {
        row["name"]
        for row in memory.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "relations" in tables
    version = memory.conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()["value"]
    assert version == "3"

    memory.ensure_entity("user")
    memory.ensure_entity("Ayesha")
    relation_id, changed = memory.add_relation("user", "Ayesha", "sister_of")
    assert changed is True
    assert memory.get_relation(relation_id)["relation_type"] == "sister_of"
    memory.close()
