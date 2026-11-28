from hera.memory import MemoryStore
from hera.nightly import _parse_facts, extract_facts


class FakeProvider:
    model = "fake"

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[str] = []

    def complete(self, messages, *, reasoning_effort=None):
        from hera.llm import Completion

        self.calls.append(messages[-1].content)
        return Completion(model="fake", content=self.content)


def test_parse_facts_plain_json() -> None:
    facts = _parse_facts('[{"attribute": "name", "value": "Mutaal"}]')
    assert facts == [{"attribute": "name", "value": "Mutaal"}]


def test_parse_facts_tolerates_markdown_fence() -> None:
    text = "```json\n[{\"attribute\": \"city\", \"value\": \"Lahore\"}]\n```"
    assert _parse_facts(text) == [{"attribute": "city", "value": "Lahore"}]


def test_parse_facts_tolerates_prose_around_json() -> None:
    text = "Here are the facts: [{\"attribute\": \"allergy\", \"value\": \"peanuts\"}] done."
    assert _parse_facts(text) == [{"attribute": "allergy", "value": "peanuts"}]


def test_parse_facts_rejects_garbage() -> None:
    assert _parse_facts("no json here") == []
    assert _parse_facts("") == []


def test_parse_facts_drops_empty_and_overlong() -> None:
    text = '[{"attribute":"a","value":""},{"attribute":"x","value":"y"*501}]'
    assert _parse_facts(text) == []


def _store_with_journal() -> MemoryStore:
    m = MemoryStore(":memory:")
    m.journal_add("user: my name is Mutaal and I take coffee black\nhera: noted")
    m.journal_add("user: the deadline is Friday\nhera: ok")
    return m


def test_extract_writes_facts_and_advances_cursor() -> None:
    m = _store_with_journal()
    provider = FakeProvider(
        '[{"attribute": "name", "value": "Mutaal"}, {"attribute": "coffee", "value": "black"}]'
    )
    result = extract_facts(m, provider)

    assert result.scanned == 2
    assert result.written == 2
    assert result.cursor == 2  # last journal id

    entity = m.ensure_entity("user")
    facts = {(f.attribute, f.value, f.source) for f in m.current_facts(entity)}
    assert ("name", "Mutaal", "nightly") in facts
    assert ("coffee", "black", "nightly") in facts


def test_extract_is_idempotent_via_cursor() -> None:
    m = _store_with_journal()
    provider = FakeProvider('[{"attribute": "name", "value": "Mutaal"}]')

    first = extract_facts(m, provider)
    second = extract_facts(m, provider)

    assert first.written == 1
    assert second.scanned == 0  # cursor advanced past all rows
    assert second.written == 0
    entity = m.ensure_entity("user")
    assert len(m.current_facts(entity)) == 1  # no duplicates


def test_extract_skips_duplicate_facts() -> None:
    m = _store_with_journal()
    provider = FakeProvider('[{"attribute": "name", "value": "Mutaal"}]')

    # Pre-seed the same fact, then run: the extractor must not duplicate it.
    entity = m.ensure_entity("user")
    m.add_fact(entity, "name", "Mutaal", source="explicit")
    result = extract_facts(m, provider)

    assert result.written == 0
    assert len(m.current_facts(entity)) == 1


def test_extract_retires_conflicting_fact_values() -> None:
    m = _store_with_journal()
    entity = m.ensure_entity("user")
    m.add_fact(entity, "city", "Lahore", source="explicit")
    provider = FakeProvider('[{"attribute": "city", "value": "Islamabad"}]')

    result = extract_facts(m, provider)

    assert result.written == 1
    assert [(fact.value, fact.source) for fact in m.current_facts(entity)] == [
        ("Islamabad", "nightly")
    ]
