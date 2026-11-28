from hera.explicit_memory import parse_explicit_memory, remember_explicit
from hera.memory import MemoryStore


def test_parse_common_explicit_facts() -> None:
    assert parse_explicit_memory("Remember that my name is Mutaal.") == {
        "attribute": "name",
        "value": "Mutaal",
        "text": "my name is Mutaal",
    }
    assert parse_explicit_memory("remember I like black coffee")["attribute"] == "likes"
    assert parse_explicit_memory("Remember that I live in Lahore.")["value"] == "Lahore"
    assert parse_explicit_memory("remember that I don't like cold weather")["attribute"] == "dislikes"


def test_secrets_and_non_requests_are_not_stored() -> None:
    assert parse_explicit_memory("what is an api?") is None
    assert parse_explicit_memory("remember my password is hunter2") is None
    assert parse_explicit_memory("remember my api key is abc123") is None


def test_remember_explicit_writes_immediately_and_retires_conflicts() -> None:
    memory = MemoryStore(":memory:")
    _, changed = remember_explicit(memory, "Remember that my favorite color is blue.")
    assert changed is True
    assert [(fact.attribute, fact.value) for fact in memory.profile("user")] == [
        ("favorite color", "blue")
    ]

    _, changed = remember_explicit(memory, "Remember that my favorite color is green.")
    assert changed is True
    assert [(fact.attribute, fact.value) for fact in memory.profile("user")] == [
        ("favorite color", "green")
    ]


def test_unstructured_explicit_note_is_immediately_recallable() -> None:
    memory = MemoryStore(":memory:")
    remember_explicit(memory, "Remember that we ordered a tiny rubber duck for launch.")
    assert any("rubber duck" in entry for entry in memory.recall("rubber duck"))
    assert memory.conn.execute("SELECT importance FROM journal").fetchone()[0] == 1.0
