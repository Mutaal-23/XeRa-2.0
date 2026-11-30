"""Semantic document retrieval: indexing, fusion, scope, fallback and backfill."""

import pytest
from fastapi.testclient import TestClient

from hera.api.turns import _document_context
from hera.main import app
from hera.memory import MemoryStore
from hera.semantic import (
    backfill_document_embeddings,
    hybrid_document_search,
    index_document_pending,
)

MODEL = "fake-doc"


class BucketEmbedder:
    """Deterministic 2-dim embedding: dress/frock vs everything else."""

    model = MODEL

    def embed(self, texts):
        out: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            if "dress" in lower or "frock" in lower:
                out.append([1.0, 0.0])
            else:
                out.append([0.0, 1.0])
        return out


class BrokenEmbedder(BucketEmbedder):
    def embed(self, texts):
        raise RuntimeError("embedder unavailable")


class ShortEmbedder(BucketEmbedder):
    def embed(self, texts):
        return [[1.0, 0.0]]


def _memory() -> MemoryStore:
    return MemoryStore(":memory:")


def test_document_create_indexes_chunk_vectors_atomically() -> None:
    memory = _memory()
    document_id = memory.document_create(
        "notes.txt",
        ["green dress", "deploy script"],
        agent="hera",
        vectors=[[1.0, 0.0], [0.0, 1.0]],
        model=MODEL,
    )

    assert memory.document_embedding_count(MODEL) == 2
    assert memory.document_get(document_id)["chunks"] == 2
    assert memory.document_search("deploy", agent="hera")[0]["document_id"] == document_id


@pytest.mark.parametrize(
    "vectors,model",
    [
        ([[1.0, 0.0]], MODEL),  # one vector for two chunks
        ([[1.0, 0.0], [0.0, 1.0]], None),  # a model is required
        ([[1.0, 0.0], [0.0, 1.0]], ""),  # an empty model is not a model
    ],
)
def test_document_create_rejects_bad_vectors_before_writing(vectors, model) -> None:
    memory = _memory()
    with pytest.raises(ValueError):
        memory.document_create(
            "notes.txt", ["one", "two"], vectors=vectors, model=model
        )
    assert memory.document_list() == []
    assert memory.document_embedding_count(MODEL) == 0


def test_document_add_chunks_indexes_vectors_in_one_transaction() -> None:
    memory = _memory()
    document_id = memory.document_create("notes.txt", ["green dress"], agent="hera")

    added = memory.document_add_chunks(
        document_id, ["deploy script"], vectors=[[0.0, 1.0]], model=MODEL
    )

    assert added == 1
    assert memory.document_embedding_count(MODEL) == 1
    assert memory.document_get(document_id)["chunks"] == 2


def test_opening_an_older_database_adds_the_embedding_table(tmp_path) -> None:
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE documents (id TEXT PRIMARY KEY, filename TEXT NOT NULL, "
        "agent TEXT NOT NULL DEFAULT 'hera', "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.execute(
        "CREATE TABLE document_chunks (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE, "
        "chunk_index INTEGER NOT NULL, text TEXT NOT NULL)"
    )
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', '1')")
    conn.commit()
    conn.close()

    memory = MemoryStore(path)
    tables = {
        row["name"]
        for row in memory.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "document_chunk_embeddings" in tables
    version = memory.conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()["value"]
    assert version == "3"
    document_id = memory.document_create(
        "notes.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )
    assert memory.document_embedding_count(MODEL) == 1
    assert memory.document_delete(document_id) is True
    assert memory.document_embedding_count(MODEL) == 0


def test_hybrid_search_fuses_bm25_and_cosine() -> None:
    memory = _memory()
    both = memory.document_create(
        "both.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )
    keyword = memory.document_create(
        "keyword.txt", ["green shoes"], agent="hera", vectors=[[0.0, 1.0]], model=MODEL
    )

    results = memory.document_hybrid_search(
        "green dress",
        query_vector=[1.0, 0.0],
        model=MODEL,
        limit=3,
        min_score=0.5,
    )

    assert results[0]["document_id"] == both
    assert results[0]["fts_score"] is not None
    assert results[0]["vector_score"] is not None
    assert keyword in {row["document_id"] for row in results}
    by_doc = {row["document_id"]: row for row in results}
    assert by_doc[keyword]["fts_score"] is not None
    assert by_doc[keyword]["vector_score"] is None


def test_vector_only_chunk_survives_when_keywords_do_not_match() -> None:
    memory = _memory()
    frock = memory.document_create(
        "frock.txt", ["a verdant frock"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )

    results = hybrid_document_search(
        memory, "green dress", embedder=BucketEmbedder(), agent="hera", k=2
    )

    assert results[0]["document_id"] == frock
    assert results[0]["fts_score"] is None
    assert results[0]["vector_score"] is not None


def test_hybrid_search_is_scoped_by_agent() -> None:
    memory = _memory()
    hera = memory.document_create(
        "hera.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )
    xeno = memory.document_create(
        "xeno.txt",
        ["green dress deploy"],
        agent="xeno",
        vectors=[[1.0, 0.0]],
        model=MODEL,
    )

    results = memory.document_hybrid_search(
        "green dress dress",
        agent="hera",
        query_vector=[1.0, 0.0],
        model=MODEL,
        limit=5,
        min_score=0.0,
    )

    assert {row["document_id"] for row in results} == {hera}
    assert xeno not in {row["document_id"] for row in results}


def test_hybrid_search_dedupes_identical_chunk_text() -> None:
    memory = _memory()
    memory.document_create(
        "first.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )
    memory.document_create(
        "second.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )

    results = memory.document_hybrid_search(
        "green dress",
        limit=5,
        agent="hera",
        query_vector=[1.0, 0.0],
        model=MODEL,
        min_score=0.0,
    )

    assert len(results) == 1


def test_hybrid_search_falls_back_to_bm25_without_a_vector() -> None:
    memory = _memory()
    document_id = memory.document_create(
        "green.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )

    results = memory.document_hybrid_search("green dress", agent="hera", limit=3)

    assert results[0]["document_id"] == document_id
    assert results[0]["fts_score"] is not None
    assert results[0]["vector_score"] is None


def test_hybrid_document_search_falls_back_when_the_embedder_fails() -> None:
    memory = _memory()
    document_id = memory.document_create(
        "green.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )

    results = hybrid_document_search(
        memory, "green dress", embedder=BrokenEmbedder(), agent="hera"
    )

    assert results[0]["document_id"] == document_id
    assert results[0]["vector_score"] is None


def test_model_mismatch_uses_bm25_until_backfill_replaces_vectors() -> None:
    memory = _memory()
    document_id = memory.document_create(
        "green.txt", ["green dress"], agent="hera", vectors=[[1.0, 0.0]], model="old-model"
    )

    # The configured model has no vectors yet, so retrieval is keyword-only.
    before = hybrid_document_search(
        memory, "green dress", embedder=BucketEmbedder(), agent="hera", min_score=0.0
    )
    assert before[0]["document_id"] == document_id
    assert before[0]["vector_score"] is None

    assert backfill_document_embeddings(memory, BucketEmbedder()) == 1
    assert memory.document_embedding_count("old-model") == 0
    assert memory.document_embedding_count(MODEL) == 1

    after = hybrid_document_search(
        memory, "green dress", embedder=BucketEmbedder(), agent="hera", min_score=0.0
    )
    assert after[0]["vector_score"] is not None


def test_delete_document_removes_keyword_rows_and_vectors() -> None:
    memory = _memory()
    document_id = memory.document_create(
        "notes.txt",
        ["green dress", "deploy script"],
        agent="hera",
        vectors=[[1.0, 0.0], [0.0, 1.0]],
        model=MODEL,
    )

    assert memory.document_delete(document_id) is True
    assert memory.document_get(document_id) is None
    assert memory.document_embedding_count(MODEL) == 0
    assert memory.document_search("green dress", agent="hera") == []


def test_backfill_pages_with_a_stable_cursor() -> None:
    memory = _memory()
    memory.document_create(
        "many.txt", [f"chunk {index} dress" for index in range(5)], agent="hera"
    )
    embedder = BucketEmbedder()

    first, cursor = index_document_pending(memory, embedder, limit=2)
    assert first == 2
    second, cursor = index_document_pending(memory, embedder, limit=2, after_id=cursor)
    assert second == 2
    third, cursor = index_document_pending(memory, embedder, limit=2, after_id=cursor)
    assert third == 1
    assert index_document_pending(memory, embedder, limit=2, after_id=cursor) == (
        0,
        cursor,
    )
    assert memory.document_embedding_count(MODEL) == 5


def test_backfill_is_bounded_by_max_batches() -> None:
    memory = _memory()
    memory.document_create(
        "many.txt", [f"chunk {index}" for index in range(6)], agent="hera"
    )

    indexed = backfill_document_embeddings(
        memory, BucketEmbedder(), batch=2, max_batches=2
    )

    assert indexed == 4
    assert memory.document_embedding_count(MODEL) == 4


def test_index_document_pending_ignores_misaligned_embedder_output() -> None:
    memory = _memory()
    memory.document_create("notes.txt", ["one", "two"], agent="hera")

    assert index_document_pending(memory, ShortEmbedder(), limit=2) == (0, 0)
    assert memory.document_embedding_count(MODEL) == 0


def test_document_upload_indexes_vectors_when_available(monkeypatch, tmp_path) -> None:
    memory = MemoryStore(tmp_path / "hera.db")
    monkeypatch.setattr("hera.api.documents.get_memory", lambda: memory)
    monkeypatch.setattr(
        "hera.api.documents._embed_chunks",
        lambda chunks: (MODEL, [[1.0, 0.0] for _ in chunks]),
    )
    client = TestClient(app)

    response = client.post(
        "/api/v1/documents",
        content=b"Green dress notes.",
        headers={"X-Filename": "dress.txt", "X-Agent": "hera"},
    )

    assert response.status_code == 201
    assert memory.document_embedding_count(MODEL) == 1


def test_document_upload_stays_keyword_searchable_without_vectors(
    monkeypatch, tmp_path
) -> None:
    memory = MemoryStore(tmp_path / "hera.db")
    monkeypatch.setattr("hera.api.documents.get_memory", lambda: memory)
    monkeypatch.setattr("hera.api.documents._embed_chunks", lambda chunks: (None, None))
    client = TestClient(app)

    response = client.post(
        "/api/v1/documents",
        content=b"The launch codename is Orion.",
        headers={"X-Filename": "launch.txt", "X-Agent": "hera"},
    )

    assert response.status_code == 201
    assert memory.document_embedding_count(MODEL) == 0
    assert memory.document_search("Orion", agent="hera")[0]["filename"] == "launch.txt"


def test_document_context_uses_vector_retrieval(monkeypatch) -> None:
    memory = _memory()
    document_id = memory.document_create(
        "frock.txt", ["a verdant frock"], agent="hera", vectors=[[1.0, 0.0]], model=MODEL
    )
    monkeypatch.setattr("hera.embeddings.from_settings", lambda: BucketEmbedder())

    context = _document_context(memory, "green dress", "hera")

    assert any(f"Document {document_id}" in line for line in context)
    assert any("frock.txt" in line and "[chunk 1]" in line for line in context)


def test_document_context_skips_scratch_agents() -> None:
    memory = _memory()
    memory.document_create(
        "notes.txt", ["green dress"], agent="forge", vectors=[[1.0, 0.0]], model=MODEL
    )

    assert _document_context(memory, "green dress", "forge") == []
