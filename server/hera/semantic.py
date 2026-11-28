"""Semantic recall: embed the journal, search it by meaning.

Runs beside keyword recall and never replaces it. Both feed the same turn; a
failure here must never break a conversation, so callers guard it.
"""

from __future__ import annotations

from hera.embeddings import LocalEmbedder
from hera.memory import MemoryStore

__all__ = ["index_pending", "recall"]


def index_pending(memory: MemoryStore, embedder: LocalEmbedder, limit: int = 50) -> int:
    """Embed journal entries that have no vector yet. Returns how many."""
    rows = memory.journal_unembedded(embedder.model, limit)
    if not rows:
        return 0
    vectors = embedder.embed([row["entry"] for row in rows])
    for row, vector in zip(rows, vectors, strict=True):
        memory.embedding_put(row["id"], embedder.model, vector)
    return len(rows)


def recall(
    memory: MemoryStore,
    embedder: LocalEmbedder,
    query: str,
    k: int = 3,
    min_score: float = 0.25,
    agent_id: str | None = None,
) -> list[str]:
    """Return dated journal entries closest in meaning to ``query``."""
    text = query.strip()
    if not text:
        return []
    vector = embedder.embed([text])[0]
    return memory.embedding_search(
        vector,
        embedder.model,
        k=k,
        min_score=min_score,
        agent_id=agent_id,
    )
