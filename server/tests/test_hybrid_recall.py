from datetime import UTC, datetime, timedelta

from hera.memory import MemoryStore
from hera.semantic import hybrid_recall


class QueryEmbedder:
    model = "fake-hybrid"

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class BrokenEmbedder(QueryEmbedder):
    def embed(self, texts):
        raise RuntimeError("embedder unavailable")


def _add(memory, entry, vector=None, *, importance=0.5, recalls=0, created_at=None):
    journal_id = memory.journal_add(entry, importance=importance)
    if vector is not None:
        memory.embedding_put(journal_id, QueryEmbedder.model, vector)
    if recalls:
        memory.conn.execute(
            "UPDATE journal SET recall_count = ? WHERE id = ?", (recalls, journal_id)
        )
    if created_at:
        memory.conn.execute(
            "UPDATE journal SET created_at = ? WHERE id = ?", (created_at, journal_id)
        )
    memory.conn.commit()
    return journal_id


def test_rrf_boosts_candidate_found_by_both_sources() -> None:
    memory = MemoryStore(":memory:")
    both = _add(memory, "alpha shared memory", [1.0, 0.0])
    _add(memory, "alpha keyword only")
    _add(memory, "semantic only", [0.8, 0.2])

    selected = hybrid_recall(
        memory, "alpha", embedder=QueryEmbedder(), k=3, min_score=0.0
    )
    assert selected[0].journal_id == both
    assert selected[0].fts_score is not None
    assert selected[0].vector_score is not None


def test_vector_only_and_fts_only_candidates_survive() -> None:
    memory = MemoryStore(":memory:")
    fts_only = _add(memory, "alpha keyword memory")
    vector_only = _add(memory, "semantic memory", [1.0, 0.0])

    assert hybrid_recall(memory, "alpha", k=1)[0].journal_id == fts_only
    semantic = hybrid_recall(
        memory, "the and", embedder=QueryEmbedder(), k=1, min_score=0.0
    )
    assert semantic[0].journal_id == vector_only


def test_embedding_failure_falls_back_to_fts() -> None:
    memory = MemoryStore(":memory:")
    journal_id = _add(memory, "alpha fallback memory")
    selected = hybrid_recall(memory, "alpha", embedder=BrokenEmbedder(), k=1)
    assert selected[0].journal_id == journal_id


def test_exact_duplicates_collapse() -> None:
    memory = MemoryStore(":memory:")
    _add(memory, "alpha duplicate", [1.0, 0.0])
    _add(memory, "alpha duplicate", [1.0, 0.0])
    selected = hybrid_recall(
        memory, "alpha", embedder=QueryEmbedder(), k=3, min_score=0.0
    )
    assert len(selected) == 1


def test_mmr_prefers_diversity_over_near_duplicate() -> None:
    memory = MemoryStore(":memory:")
    _add(memory, "alpha beta one", [1.0, 0.0])
    _add(memory, "alpha beta two", [1.0, 0.0])
    diverse = _add(memory, "gamma different", [0.0, 1.0])

    selected = hybrid_recall(
        memory, "alpha beta gamma", embedder=QueryEmbedder(), k=2, min_score=0.0
    )
    assert len(selected) == 2
    assert diverse in {candidate.journal_id for candidate in selected}


def test_recency_importance_and_repetition_are_bounded_weights() -> None:
    memory = MemoryStore(":memory:")
    now = datetime(2026, 11, 28, tzinfo=UTC)
    old = now - timedelta(days=120)
    _add(memory, "alpha old repeated", [1.0, 0.0], recalls=20, created_at=old.isoformat())
    fresh = _add(memory, "alpha fresh important", [1.0, 0.0], importance=1.0, created_at=now.isoformat())

    selected = hybrid_recall(
        memory, "alpha", embedder=QueryEmbedder(), k=2, min_score=0.0, now=now
    )
    assert selected[0].journal_id == fresh
