"""Hybrid memory recall: FTS + vectors, RRF, recency and MMR."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime

from hera.embeddings import LocalEmbedder
from hera.memory import MemoryStore, RecallCandidate, scratch_agent_ids

__all__ = [
    "backfill_document_embeddings",
    "hybrid_document_search",
    "hybrid_recall",
    "index_document_pending",
    "index_pending",
    "recall",
]


def index_pending(memory: MemoryStore, embedder: LocalEmbedder, limit: int = 50) -> int:
    """Embed journal entries that have no vector yet. Returns how many.

    Scratch-agent rows are skipped: they are short-lived working notes, and
    embedding them would put intern content into the personal recall pool.
    """
    rows = memory.journal_unembedded(
        embedder.model, limit, exclude_agents=scratch_agent_ids()
    )
    if not rows:
        return 0
    vectors = embedder.embed([row["entry"] for row in rows])
    if len(vectors) != len(rows):
        # A misbehaving embedder must not misalign ids and vectors.
        return 0
    for row, vector in zip(rows, vectors, strict=True):
        memory.embedding_put(row["id"], embedder.model, vector)
    return len(rows)


def index_document_pending(
    memory: MemoryStore,
    embedder: LocalEmbedder,
    limit: int = 50,
    *,
    after_id: int = 0,
) -> tuple[int, int]:
    """Embed document chunks that have no vector for this model.

    Returns ``(indexed, cursor)``; pass the cursor back as ``after_id`` to page
    through a large library without holding a transaction open across batches.
    """
    limit = max(1, int(limit))
    rows = memory.document_chunk_unembedded(
        embedder.model, limit=limit, after_id=after_id
    )
    if not rows:
        return 0, int(after_id)
    vectors = embedder.embed([row["text"] for row in rows])
    if len(vectors) != len(rows):
        # A misbehaving embedder must not misalign ids and vectors.
        return 0, int(after_id)
    memory.document_embeddings_put(
        embedder.model,
        [(row["id"], vector) for row, vector in zip(rows, vectors, strict=True)],
    )
    return len(rows), int(rows[-1]["id"])


def backfill_document_embeddings(
    memory: MemoryStore,
    embedder: LocalEmbedder,
    *,
    batch: int = 50,
    max_batches: int = 20,
) -> int:
    """Index every unembedded chunk in bounded batches. Returns how many."""
    batch = max(1, int(batch))
    indexed = 0
    cursor = 0
    for _ in range(max(1, int(max_batches))):
        count, cursor = index_document_pending(
            memory, embedder, limit=batch, after_id=cursor
        )
        indexed += count
        if count < batch:
            break
    return indexed


def hybrid_document_search(
    memory: MemoryStore,
    query: str,
    *,
    embedder: LocalEmbedder | None = None,
    k: int = 3,
    min_score: float = 0.25,
    agent: str | None = None,
) -> list[dict]:
    """Semantic document retrieval with a keyword-only fallback.

    The query is embedded only when this model already has chunk vectors. That
    keeps a cold or unavailable embedder from loading a model, and a mismatch
    between the stored and configured model falls back to BM25 until the
    scheduler backfills the new model.
    """
    text = query.strip()
    if not text or k <= 0:
        return []
    vector: list[float] | None = None
    model: str | None = None
    if embedder is not None:
        try:
            model = embedder.model
            if memory.document_embedding_count(model) > 0:
                query_vector = embedder.embed([text])[0]
                if query_vector:
                    vector = query_vector
                else:
                    model = None
            else:
                model = None
        except Exception:  # noqa: BLE001 - BM25-only retrieval is the fallback
            vector, model = None, None
    return memory.document_hybrid_search(
        text,
        limit=k,
        agent=agent,
        query_vector=vector,
        model=model,
        min_score=min_score,
    )


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left)) or 1.0
    right_norm = math.sqrt(sum(value * value for value in right)) or 1.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _similarity(left: RecallCandidate, right: RecallCandidate) -> float:
    if left.vector and right.vector:
        return max(0.0, _cosine(left.vector, right.vector))
    a, b = _tokens(left.entry), _tokens(right.entry)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _recency(created_at: str, now: datetime) -> float:
    try:
        stamp = datetime.fromisoformat(created_at)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        age_days = max(0.0, (now - stamp).total_seconds() / 86400)
    except (TypeError, ValueError):
        return 1.0
    return max(0.35, 0.5 ** (age_days / 30))


def hybrid_recall(
    memory: MemoryStore,
    query: str,
    *,
    embedder: LocalEmbedder | None = None,
    k: int = 3,
    min_score: float = 0.25,
    agent_id: str | None = None,
    now: datetime | None = None,
) -> list[RecallCandidate]:
    """Rank a bounded FTS/vector pool with RRF, weights, dedupe and MMR."""
    text = query.strip()
    if not text or k <= 0:
        return []
    pool = min(100, max(20, k * 8))
    excluded = () if agent_id else scratch_agent_ids()
    fts = memory.fts_candidates(
        text, agent_id=agent_id, exclude_agents=excluded, limit=pool
    )
    vectors: list[RecallCandidate] = []
    if embedder is not None:
        try:
            query_vector = embedder.embed([text])[0]
            vectors = memory.embedding_candidates(
                query_vector,
                embedder.model,
                k=pool,
                min_score=min_score,
                agent_id=agent_id,
                exclude_agents=excluded,
            )
        except Exception:  # noqa: BLE001 - FTS-only recall is the fallback
            vectors = []

    rrf: dict[int, float] = {}
    merged: dict[int, RecallCandidate] = {}
    for rank, candidate in enumerate(fts, 1):
        merged[candidate.journal_id] = candidate
        rrf[candidate.journal_id] = 1.0 / (60 + rank)
    for rank, candidate in enumerate(vectors, 1):
        existing = merged.get(candidate.journal_id)
        if existing is None:
            merged[candidate.journal_id] = candidate
        else:
            existing.vector_score = candidate.vector_score
            existing.vector = candidate.vector
        rrf[candidate.journal_id] = rrf.get(candidate.journal_id, 0.0) + 1.0 / (60 + rank)

    if not merged:
        return []
    if embedder is not None:
        hydrated = memory.vectors_for(list(merged), embedder.model)
        for journal_id, vector in hydrated.items():
            merged[journal_id].vector = vector

    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    adjusted: dict[int, float] = {}
    for journal_id, candidate in merged.items():
        recency = _recency(candidate.created_at, current)
        importance = 0.5 + candidate.importance
        repetition = max(0.25, 1.0 / (1.0 + 0.20 * max(0, candidate.recall_count - 1)))
        adjusted[journal_id] = rrf[journal_id] * recency * importance * repetition

    unique: dict[str, RecallCandidate] = {}
    for candidate in sorted(
        merged.values(),
        key=lambda item: (-adjusted[item.journal_id], -item.journal_id),
    ):
        key = " ".join(candidate.entry.lower().split())
        if key not in unique:
            unique[key] = candidate
    candidates = list(unique.values())
    best = max((adjusted[item.journal_id] for item in candidates), default=1.0) or 1.0

    selected: list[RecallCandidate] = []
    remaining = candidates[:]
    while remaining and len(selected) < k:
        def score(candidate: RecallCandidate) -> tuple[float, float, int]:
            redundancy = max(
                (_similarity(candidate, chosen) for chosen in selected),
                default=0.0,
            )
            relevance = adjusted[candidate.journal_id] / best
            return (0.75 * relevance - 0.25 * redundancy, adjusted[candidate.journal_id], candidate.journal_id)

        chosen = max(remaining, key=score)
        selected.append(chosen)
        remaining.remove(chosen)
    return selected


def recall(
    memory: MemoryStore,
    embedder: LocalEmbedder,
    query: str,
    k: int = 3,
    min_score: float = 0.25,
    agent_id: str | None = None,
) -> list[str]:
    """Compatibility wrapper returning dated hybrid-recall strings."""
    return [
        memory.format_recall(candidate)
        for candidate in hybrid_recall(
            memory,
            query,
            embedder=embedder,
            k=k,
            min_score=min_score,
            agent_id=agent_id,
        )
    ]
