from hera.memory import MemoryStore
from hera.semantic import index_pending, recall


class FakeEmbedder:
    """Deterministic 4-dim bag-of-letters embedding."""

    model = "fake-mini"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0, 0.0, 0.0, 0.0]
            for ch in text.lower():
                vec[ord(ch) % 4] += 1.0
            out.append(vec)
        return out


def test_index_pending_embeds_once() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("I love dark roast coffee in the morning")
    memory.journal_add("The deploy script fails on python 3.14")
    embedder = FakeEmbedder()

    assert index_pending(memory, embedder) == 2
    assert index_pending(memory, embedder) == 0  # nothing new


def test_semantic_recall_finds_meaning() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("my favourite coffee is a dark roast")
    memory.journal_add("the server binds to localhost on port 8787")
    memory.journal_add("I hate cold weather and snow")
    embedder = FakeEmbedder()
    index_pending(memory, embedder)

    hits = recall(memory, embedder, "a dark roast coffee", k=1, min_score=0.0)
    assert hits and "coffee" in hits[0]
    assert hits[0].startswith("[")


def test_semantic_recall_is_scoped_by_agent() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("Hera likes the blue dress", agent_id="hera")
    memory.journal_add("Xeno likes the deploy script", agent_id="xeno")
    embedder = FakeEmbedder()
    index_pending(memory, embedder)

    hera = recall(memory, embedder, "blue dress", agent_id="hera", min_score=0.0)
    xeno = recall(memory, embedder, "deploy script", agent_id="xeno", min_score=0.0)
    assert any("blue dress" in hit for hit in hera)
    assert all("deploy script" not in hit for hit in hera)
    assert any("deploy script" in hit for hit in xeno)


def test_recall_empty_query_and_min_score() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("anything at all")
    embedder = FakeEmbedder()
    index_pending(memory, embedder)

    assert recall(memory, embedder, "   ") == []
    assert recall(memory, embedder, "zzz", min_score=2.0) == []


def test_build_plan_merges_extra_recall() -> None:
    from hera.memory import MemoryStore as Store
    from hera.orchestration import build_plan
    from hera.persona import load_persona

    memory = Store(":memory:")
    plan = build_plan(
        question="what did we say about coffee",
        persona=load_persona(),
        memory=memory,
        extra_recall=["semantic: the coffee grinder broke"],
    )
    user = plan.messages[-1].content
    assert "semantic: the coffee grinder broke" in user


def test_scratch_rows_are_not_embedded() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("Hera likes the blue dress", agent_id="hera")
    memory.journal_add("forge scratch notes about the blue dress", agent_id="forge")
    embedder = FakeEmbedder()

    assert index_pending(memory, embedder) == 1
    count = memory.conn.execute("SELECT COUNT(*) AS n FROM journal_embeddings").fetchone()["n"]
    assert count == 1
    # A second pass still has nothing to do: the scratch row stays unindexed.
    assert index_pending(memory, embedder) == 0


def test_unscoped_recall_never_returns_scratch_rows() -> None:
    memory = MemoryStore(":memory:")
    memory.journal_add("the blue dress is in the wardrobe", agent_id="hera")
    memory.journal_add("forge scratch build about the blue dress", agent_id="forge")
    embedder = FakeEmbedder()
    index_pending(memory, embedder)

    hits = recall(memory, embedder, "blue dress", min_score=0.0)
    assert hits
    assert all("scratch build" not in hit for hit in hits)


def test_index_pending_ignores_mismatched_embedder_output() -> None:
    class ShortEmbedder:
        model = "short"

        def embed(self, texts):
            return [[1.0, 0.0]]

    memory = MemoryStore(":memory:")
    memory.journal_add("one")
    memory.journal_add("two")

    assert index_pending(memory, ShortEmbedder()) == 0
    count = memory.conn.execute("SELECT COUNT(*) AS n FROM journal_embeddings").fetchone()["n"]
    assert count == 0
