from hera.memory import MemoryStore
from hera.nightly import CURSOR_KEY, _parse_facts, extract_facts


class FakeProvider:
    model = "fake"

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[str] = []

    def complete(self, messages, *, reasoning_effort=None):
        from hera.llm import Completion

        self.calls.append(messages[-1].content)
        return Completion(model="fake", content=self.content)


class BrokenProvider:
    model = "fake"

    def complete(self, messages, *, reasoning_effort=None):
        raise RuntimeError("provider down")


def test_parse_facts_plain_json() -> None:
    facts = _parse_facts('[{"attribute": "name", "value": "Mutaal"}]')
    assert facts == [{"attribute": "name", "value": "Mutaal"}]


def test_parse_facts_tolerates_markdown_fence() -> None:
    text = "```json\n[{\"attribute\": \"city\", \"value\": \"Lahore\"}]\n```"
    assert _parse_facts(text) == [{"attribute": "city", "value": "Lahore"}]


def test_parse_facts_tolerates_prose_around_json() -> None:
    text = "Here are the facts: [{\"attribute\": \"allergy\", \"value\": \"peanuts\"}] done."
    assert _parse_facts(text) == [{"attribute": "allergy", "value": "peanuts"}]


def test_parse_facts_reports_unusable_output_as_none() -> None:
    assert _parse_facts("no json here") is None
    assert _parse_facts("") is None
    assert _parse_facts("   ") is None
    assert _parse_facts('{"attribute": "name", "value": "Mutaal"}') is None


def test_parse_facts_accepts_an_empty_array() -> None:
    assert _parse_facts("[]") == []


def test_parse_facts_drops_empty_and_overlong() -> None:
    text = (
        '[{"attribute":"a","value":""},'
        '{"attribute":"x","value":"' + "y" * 501 + '"},'
        '{"attribute":"' + "k" * 81 + '","value":"v"}]'
    )
    assert _parse_facts(text) == []


def test_parse_facts_keeps_boundary_lengths() -> None:
    text = '[{"attribute":"k' + "k" * 79 + '","value":"' + "v" * 500 + '"}]'
    facts = _parse_facts(text)
    assert facts is not None and len(facts[0]["value"]) == 500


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
    assert result.ok is True

    entity = m.ensure_entity("user")
    facts = {(f.attribute, f.value, f.source) for f in m.current_facts(entity)}
    assert ("name", "Mutaal", "nightly") in facts
    assert ("coffee", "black", "nightly") in facts
    assert all(f.confidence == 0.7 for f in m.current_facts(entity))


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


def test_extract_never_retires_a_stronger_explicit_fact() -> None:
    m = _store_with_journal()
    entity = m.ensure_entity("user")
    explicit = m.add_fact(entity, "city", "Lahore", source="explicit", confidence=1.0)
    provider = FakeProvider('[{"attribute": "city", "value": "Islamabad"}]')

    result = extract_facts(m, provider)

    assert result.written == 0
    facts = m.current_facts(entity)
    assert [(fact.id, fact.value, fact.source) for fact in facts] == [
        (explicit, "Lahore", "explicit")
    ]


def test_extract_never_retires_a_correction() -> None:
    m = _store_with_journal()
    entity = m.ensure_entity("user")
    original = m.add_fact(entity, "drink", "tea", source="explicit")
    corrected = m.correct_fact(original, "coffee")
    provider = FakeProvider('[{"attribute": "drink", "value": "soda"}]')

    result = extract_facts(m, provider)

    assert result.written == 0
    assert [fact.id for fact in m.current_facts(entity)] == [corrected]


def test_extract_replaces_an_equally_weak_nightly_fact() -> None:
    m = _store_with_journal()
    provider = FakeProvider('[{"attribute": "city", "value": "Lahore"}]')
    extract_facts(m, provider)
    m.journal_add("user: I moved to Islamabad")

    provider = FakeProvider('[{"attribute": "city", "value": "Islamabad"}]')
    result = extract_facts(m, provider)

    assert result.written == 1
    entity = m.ensure_entity("user")
    assert [fact.value for fact in m.current_facts(entity)] == ["Islamabad"]


def test_extract_ignores_scratch_agent_rows() -> None:
    m = MemoryStore(":memory:")
    m.journal_add("user: my name is Mutaal", agent_id="hera")
    m.journal_add(
        "user: the staging password rotates weekly; scratch notes",
        agent_id="forge",
    )
    provider = FakeProvider('[{"attribute": "name", "value": "Mutaal"}]')

    result = extract_facts(m, provider)

    assert result.skipped == 1
    assert result.scanned == 1
    assert "staging password" not in provider.calls[0]
    assert result.written == 1
    entity = m.ensure_entity("user")
    assert [(fact.attribute, fact.value) for fact in m.current_facts(entity)] == [
        ("name", "Mutaal")
    ]


def test_extract_advances_over_a_page_of_only_scratch_rows() -> None:
    m = MemoryStore(":memory:")
    m.journal_add("forge intern working notes", agent_id="forge")
    m.journal_add("lens intern working notes", agent_id="lens")
    provider = FakeProvider('[{"attribute": "name", "value": "Mutaal"}]')

    result = extract_facts(m, provider)

    assert result.scanned == 0
    assert result.written == 0
    assert provider.calls == []
    assert m.meta_get(CURSOR_KEY) == "2"
    assert extract_facts(m, provider).scanned == 0


def test_malformed_provider_output_does_not_advance_the_cursor() -> None:
    m = _store_with_journal()
    provider = FakeProvider("I could not find any facts, sorry.")

    result = extract_facts(m, provider)

    assert result.ok is False
    assert result.written == 0
    assert result.cursor == 0
    assert m.meta_get(CURSOR_KEY, "0") == "0"

    # The entries are still there for the next attempt.
    provider = FakeProvider('[{"attribute": "name", "value": "Mutaal"}]')
    retry = extract_facts(m, provider)
    assert retry.written == 1
    assert retry.cursor == 2


def test_empty_provider_output_does_not_advance_the_cursor() -> None:
    m = _store_with_journal()
    result = extract_facts(m, FakeProvider("   "))

    assert result.ok is False
    assert m.meta_get(CURSOR_KEY, "0") == "0"


def test_explicit_empty_array_advances_the_cursor() -> None:
    m = _store_with_journal()
    result = extract_facts(m, FakeProvider("[]"))

    assert result.ok is True
    assert result.written == 0
    assert m.meta_get(CURSOR_KEY) == "2"


def test_provider_failure_leaves_the_cursor_alone() -> None:
    m = _store_with_journal()
    try:
        extract_facts(m, BrokenProvider())
    except RuntimeError:
        pass
    else:  # pragma: no cover - the provider contract is to raise
        raise AssertionError("provider failure should propagate")
    assert m.meta_get(CURSOR_KEY, "0") == "0"
