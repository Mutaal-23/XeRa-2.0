"""Memory: the store that makes her feel real.

SQLite + FTS5. Facts are retired, never edited. Aliases are merged at read
time. Every outbound call is recorded before an answer is shown. The audit log
is hash-chained.

The owner is the only entity that matters for a personal companion; the schema
generalises so other people and things can be remembered too.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
import uuid
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

GENESIS = hashlib.sha256(b"xera-genesis").hexdigest()

# Journal rows are scratchpad, not the durable record. Retention defaults keep
# recent rows, rows the extractor has not mined yet, and anything explicit.
JOURNAL_KEEP_RECENT = 200
JOURNAL_COMPACT_LIMIT = 500
DURABLE_SQL = "(importance >= 1.0 OR entry LIKE 'explicit memory:%')"

SCHEMA_VERSION = 3
EXTRACT_CURSOR_KEY = "extract_cursor"

# Graph memory is deliberately small: one bounded table, no traversal, no
# model-written edges. These caps keep recall and export predictable.
RELATION_LIMIT_MAX = 500
RELATION_EXPORT_LIMIT = 2000
RELATION_RETIRED_KEEP_DAYS = 365


@lru_cache(maxsize=1)
def scratch_agent_ids() -> frozenset[str]:
    """Agents whose journal rows are never personal memory.

    Interns run with ``privacy_scope: scratch``; whatever they happen to write
    must not become durable facts, an embedding, or part of an export.
    """
    try:
        from hera.agents import load

        return frozenset(
            name for name, agent in load().items() if agent.privacy_scope == "scratch"
        )
    except Exception:  # noqa: BLE001 - a missing roster must not leak scratch rows
        return frozenset({"forge", "sage", "lens"})

_WORDS = re.compile(r"[a-zA-Z0-9]+")
_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "what", "when", "where", "which",
    "with", "this", "that", "then", "than", "them", "they", "have", "has", "had",
    "did", "does", "doing", "about", "your", "you", "its", "his", "her", "our",
    "out", "get", "got", "will", "would", "could", "should", "can", "just",
}

# Relation matching needs a wider stop list than FTS: connective words such as
# "of" and "is" would otherwise match every relation type or entity name.
_RELATION_STOPWORDS = _STOPWORDS | {
    "a", "an", "as", "at", "be", "by", "do", "i", "if", "in", "is", "it", "me",
    "my", "of", "on", "or", "so", "to", "we", "who", "how", "why", "any", "all",
}


def _date_prefix(raw: str) -> str:
    """Format a stored UTC timestamp as the owner's local calendar date."""
    from hera.clock import as_utc, owner_timezone

    try:
        stamp = datetime.fromisoformat(raw)
        local = as_utc(stamp).astimezone(owner_timezone())
        return local.date().isoformat()
    except (TypeError, ValueError):
        return "undated"


def _normalize_relation_type(value: str) -> str:
    """Lowercase slug for a relation type; ``Sister Of`` becomes ``sister_of``."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    if not slug:
        raise ValueError("relation_type is required")
    return slug[:64]


def _normalize_relation_attributes(attributes: Mapping[str, object] | None) -> str:
    """Canonical JSON for edge attributes, so equal claims deduplicate.

    Only plain data is kept: keys are lowercased slugs, strings are collapsed
    and length-capped, and unknown objects are stringified. Nothing is derived
    or inferred; the edge renders exactly what was stored.
    """
    if not attributes:
        return "{}"
    if not isinstance(attributes, Mapping):
        raise TypeError("attributes must be a mapping")
    clean: dict[str, object] = {}
    for key, value in attributes.items():
        name = re.sub(r"[^a-z0-9]+", "_", str(key or "").strip().lower()).strip("_")[:64]
        if not name or value is None:
            continue
        if isinstance(value, (bool, int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            clean[name] = value
        elif isinstance(value, str):
            text = " ".join(value.split())[:500]
            if text:
                clean[name] = text
        elif isinstance(value, (list, tuple)):
            items = [" ".join(str(item).split())[:200] for item in value][:20]
            clean[name] = [item for item in items if item]
        else:
            clean[name] = " ".join(str(value).split())[:500]
    return json.dumps(clean, sort_keys=True, separators=(",", ":"))


def _relation_attributes(raw: str) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _relation_tokens(text: str) -> set[str]:
    """Words used to match an entity name, alias or relation type in a question."""
    return {
        token
        for token in _WORDS.findall(str(text or "").lower().replace("_", " "))
        if token not in _RELATION_STOPWORDS and len(token) > 1
    }


_RELATION_SELECT = (
    "SELECT r.id, r.source_entity_id, r.target_entity_id, r.relation_type, "
    "r.attributes, r.confidence, r.origin, r.agent_id, r.valid_from, "
    "r.valid_to, r.created_at, r.updated_at, "
    "s.name AS source_name, t.name AS target_name "
    "FROM relations r "
    "JOIN entities s ON s.id = r.source_entity_id "
    "JOIN entities t ON t.id = r.target_entity_id"
)


_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'person',
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    alias TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    attribute TEXT NOT NULL,
    value TEXT NOT NULL,
    valid_from TEXT NOT NULL DEFAULT (datetime('now')),
    valid_to TEXT,
    source TEXT NOT NULL DEFAULT 'explicit',
    confidence REAL NOT NULL DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    target_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    attributes TEXT NOT NULL DEFAULT '{}',
    confidence REAL NOT NULL DEFAULT 1.0 CHECK(confidence BETWEEN 0 AND 1),
    origin TEXT NOT NULL DEFAULT 'explicit',
    agent_id TEXT NOT NULL DEFAULT 'hera',
    valid_from TEXT NOT NULL DEFAULT (datetime('now')),
    valid_to TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (source_entity_id != target_entity_id)
);

CREATE INDEX IF NOT EXISTS idx_relations_source
    ON relations(source_entity_id, valid_to);
CREATE INDEX IF NOT EXISTS idx_relations_target
    ON relations(target_entity_id, valid_to);
CREATE INDEX IF NOT EXISTS idx_relations_agent
    ON relations(agent_id, valid_to);
CREATE UNIQUE INDEX IF NOT EXISTS idx_relations_current
    ON relations(source_entity_id, target_entity_id, relation_type, agent_id)
    WHERE valid_to IS NULL;

CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL DEFAULT 'hera',
    entry TEXT NOT NULL,
    importance REAL NOT NULL DEFAULT 0.5 CHECK(importance BETWEEN 0 AND 1),
    recall_count INTEGER NOT NULL DEFAULT 0 CHECK(recall_count >= 0),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    media_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

CREATE VIRTUAL TABLE IF NOT EXISTS journal_fts USING fts5(entry);

CREATE TABLE IF NOT EXISTS journal_embeddings (
    journal_id INTEGER PRIMARY KEY,
    model TEXT NOT NULL,
    vector TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS outbound (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL DEFAULT (datetime('now')),
    lane TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT NOT NULL,
    question_sha TEXT NOT NULL,
    answer_chars INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    seconds REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    prompt TEXT NOT NULL,
    alt TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT 'hera',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc ON document_chunks(document_id, chunk_index);
CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(text);

CREATE TABLE IF NOT EXISTS document_chunk_embeddings (
    chunk_id INTEGER PRIMARY KEY REFERENCES document_chunks(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    vector TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_chunk_embeddings_model
    ON document_chunk_embeddings(model);

CREATE TABLE IF NOT EXISTS commitments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at TEXT,
    recurrence TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tool TEXT NOT NULL,
    subject TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_at TEXT NOT NULL,
    expires_at TEXT,
    resolved_at TEXT,
    actor TEXT NOT NULL DEFAULT 'user'
);
"""


@dataclass
class Fact:
    id: int
    attribute: str
    value: str
    source: str
    confidence: float
    valid_from: str = ""


@dataclass
class RecallCandidate:
    journal_id: int
    agent_id: str
    entry: str
    created_at: str
    importance: float = 0.5
    recall_count: int = 0
    fts_score: float | None = None
    vector_score: float | None = None
    vector: list[float] | None = None


class MemoryStore:
    """SQLite-backed memory.

    FastAPI runs sync endpoints on a thread pool and the scheduler runs on its
    own thread, so one shared connection is not safe: sqlite3 rejects
    concurrent use of the same connection ("bad parameter or other API
    misuse"). A file-backed store therefore keeps one connection per thread.
    An in-memory store must stay shared, because that database lives *inside*
    one connection, so it uses a single connection plus a lock.
    """

    def __init__(self, path: str | Path = ":memory:") -> None:
        self._path = str(path)
        self._is_memory = self._path == ":memory:"
        if not self._is_memory:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._lock = threading.RLock()
        self._shared: sqlite3.Connection | None = self._open() if self._is_memory else None

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        self._migrate(conn)
        return conn

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """Idempotent upgrade of a database created by an older build.

        Every step checks the live schema, so running this on an up-to-date
        database is a no-op. The transaction is immediate so two threads (or a
        second process) cannot race the ALTER/backfill.
        """
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        try:
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(journal)")}
            if "importance" not in columns:
                conn.execute(
                    "ALTER TABLE journal ADD COLUMN importance REAL NOT NULL DEFAULT 0.5"
                )
            if "recall_count" not in columns:
                conn.execute(
                    "ALTER TABLE journal ADD COLUMN recall_count INTEGER NOT NULL DEFAULT 0"
                )
            message_columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
            if "media_id" not in message_columns:
                conn.execute("ALTER TABLE messages ADD COLUMN media_id TEXT")
            media_columns = {row["name"] for row in conn.execute("PRAGMA table_info(media)")}
            if "alt" not in media_columns:
                conn.execute("ALTER TABLE media ADD COLUMN alt TEXT NOT NULL DEFAULT ''")
            document_columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
            if "title" not in document_columns:
                conn.execute("ALTER TABLE documents ADD COLUMN title TEXT NOT NULL DEFAULT ''")
            conn.execute(
                "UPDATE journal SET importance = 1.0 "
                "WHERE importance = 0.5 AND entry LIKE 'explicit memory:%'"
            )
            rows = conn.execute(
                "SELECT id, filename FROM documents WHERE title = ''"
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE documents SET title = ? WHERE id = ?",
                    (MemoryStore._title_for(row["filename"], None), row["id"]),
                )
            # Documents gained semantic retrieval after the first release. The
            # table is created by the schema script above; repeat the guarantee
            # here for a database opened by an older build.
            tables = {
                row["name"]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            if "document_chunk_embeddings" not in tables:
                conn.execute(
                    "CREATE TABLE document_chunk_embeddings ("
                    "chunk_id INTEGER PRIMARY KEY "
                    "REFERENCES document_chunks(id) ON DELETE CASCADE,"
                    "model TEXT NOT NULL, vector TEXT NOT NULL,"
                    "created_at TEXT NOT NULL DEFAULT (datetime('now')))"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunk_embeddings_model "
                "ON document_chunk_embeddings(model)"
            )
            # Graph memory arrived after the first release. A database opened by
            # an older build has no relations table, so create it here as well as
            # in the schema script above (the script only runs on open).
            if "relations" not in tables:
                conn.execute(
                    "CREATE TABLE relations ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "source_entity_id INTEGER NOT NULL "
                    "REFERENCES entities(id) ON DELETE CASCADE,"
                    "target_entity_id INTEGER NOT NULL "
                    "REFERENCES entities(id) ON DELETE CASCADE,"
                    "relation_type TEXT NOT NULL,"
                    "attributes TEXT NOT NULL DEFAULT '{}',"
                    "confidence REAL NOT NULL DEFAULT 1.0 "
                    "CHECK(confidence BETWEEN 0 AND 1),"
                    "origin TEXT NOT NULL DEFAULT 'explicit',"
                    "agent_id TEXT NOT NULL DEFAULT 'hera',"
                    "valid_from TEXT NOT NULL DEFAULT (datetime('now')),"
                    "valid_to TEXT,"
                    "created_at TEXT NOT NULL DEFAULT (datetime('now')),"
                    "updated_at TEXT NOT NULL DEFAULT (datetime('now')),"
                    "CHECK (source_entity_id != target_entity_id))"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_relations_source "
                "ON relations(source_entity_id, valid_to)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_relations_target "
                "ON relations(target_entity_id, valid_to)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_relations_agent "
                "ON relations(agent_id, valid_to)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_relations_current "
                "ON relations(source_entity_id, target_entity_id, relation_type, agent_id) "
                "WHERE valid_to IS NULL"
            )
            version = conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
            if version is None or int(version["value"] or "0") < SCHEMA_VERSION:
                # Older builds wrote journal rows without an FTS entry, so
                # keyword recall silently missed everything already stored.
                conn.execute(
                    "INSERT INTO journal_fts (rowid, entry) "
                    "SELECT j.id, j.entry FROM journal j "
                    "LEFT JOIN journal_fts f ON f.rowid = j.id "
                    "WHERE f.rowid IS NULL"
                )
                conn.execute(
                    "DELETE FROM journal_fts WHERE rowid NOT IN (SELECT id FROM journal)"
                )
                conn.execute(
                    "INSERT INTO document_chunks_fts (rowid, text) "
                    "SELECT c.id, c.text FROM document_chunks c "
                    "LEFT JOIN document_chunks_fts f ON f.rowid = c.id "
                    "WHERE f.rowid IS NULL"
                )
                conn.execute(
                    "DELETE FROM document_chunks_fts "
                    "WHERE rowid NOT IN (SELECT id FROM document_chunks)"
                )
                conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('schema_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(SCHEMA_VERSION),),
                )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

    @property
    def conn(self) -> sqlite3.Connection:
        if self._shared is not None:
            return self._shared
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._open()
            self._local.conn = conn
        return conn

    def close(self) -> None:
        if self._shared is not None:
            self._shared.close()
            return
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """Serialise one read-modify-write against every other writer.

        The in-process RLock covers threads sharing the store; ``BEGIN
        IMMEDIATE`` takes SQLite's write lock so a second process cannot
        interleave (for example between the audit chain's read of the last
        hash and its insert).
        """
        with self._lock:
            conn = self.conn
            if conn.in_transaction:
                yield conn
                return
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.rollback()
                raise
            else:
                conn.commit()

    # -- entities and aliases -------------------------------------------------

    def add_entity(self, name: str, kind: str = "person") -> int:
        cur = self.conn.execute(
            "INSERT INTO entities (name, kind) VALUES (?, ?)", (name, kind)
        )
        self.conn.commit()
        return cur.lastrowid

    def add_alias(self, entity_id: int, alias: str) -> None:
        self.conn.execute(
            "INSERT INTO aliases (entity_id, alias) VALUES (?, ?)", (entity_id, alias)
        )
        self.conn.commit()

    def resolve(self, name: str) -> int | None:
        """Resolve a name or alias to a canonical entity id, or None."""
        row = self.conn.execute(
            """
            SELECT e.id FROM entities e
            WHERE e.name = ?
            UNION
            SELECT a.entity_id FROM aliases a WHERE a.alias = ?
            LIMIT 1
            """,
            (name, name),
        ).fetchone()
        return row["id"] if row else None

    def aliases_of(self, entity_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT alias FROM aliases WHERE entity_id = ? ORDER BY alias", (entity_id,)
        ).fetchall()
        return [r["alias"] for r in rows]

    # -- facts (retire, never edit) ------------------------------------------

    def add_fact(
        self,
        entity_id: int,
        attribute: str,
        value: str,
        source: str = "explicit",
        confidence: float = 1.0,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO facts (entity_id, attribute, value, source, confidence)
            VALUES (?, ?, ?, ?, ?)
            """,
            (entity_id, attribute, value, source, confidence),
        )
        self.conn.commit()
        return cur.lastrowid

    def retire_fact(self, fact_id: int) -> None:
        """A fact is superseded by setting valid_to; it is never deleted."""
        with self._write() as conn:
            conn.execute(
                "UPDATE facts SET valid_to = datetime('now') WHERE id = ?", (fact_id,)
            )

    def correct_fact(self, fact_id: int, new_value: str, source: str = "correction") -> int:
        """Retire the old fact and write the corrected one in one transaction."""
        value = new_value.strip()
        if not value:
            raise ValueError("value is required")
        with self._write() as conn:
            old = conn.execute(
                "SELECT entity_id, attribute FROM facts WHERE id = ?", (fact_id,)
            ).fetchone()
            if old is None:
                raise KeyError(fact_id)
            conn.execute(
                "UPDATE facts SET valid_to = datetime('now') WHERE id = ?", (fact_id,)
            )
            cur = conn.execute(
                """
                INSERT INTO facts (entity_id, attribute, value, source, confidence)
                VALUES (?, ?, ?, ?, 1.0)
                """,
                (old["entity_id"], old["attribute"], value, source),
            )
            return cur.lastrowid

    def delete_fact(self, fact_id: int) -> bool:
        """Forget one fact outright (owner request), history included."""
        with self._write() as conn:
            cur = conn.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
            return cur.rowcount > 0

    def current_facts(self, entity_id: int) -> list[Fact]:
        rows = self.conn.execute(
            """
            SELECT id, attribute, value, source, confidence, valid_from FROM facts
            WHERE entity_id = ? AND valid_to IS NULL
            ORDER BY id
            """,
            (entity_id,),
        ).fetchall()
        return [
            Fact(r["id"], r["attribute"], r["value"], r["source"], r["confidence"], r["valid_from"])
            for r in rows
        ]

    def has_current_fact(self, entity_id: int, attribute: str, value: str) -> bool:
        row = self.conn.execute(
            """
            SELECT 1 FROM facts
            WHERE entity_id = ? AND attribute = ? AND value = ? AND valid_to IS NULL
            LIMIT 1
            """,
            (entity_id, attribute, value),
        ).fetchone()
        return row is not None

    def set_current_fact(
        self,
        entity_id: int,
        attribute: str,
        value: str,
        *,
        source: str = "explicit",
        confidence: float = 1.0,
    ) -> tuple[int, bool]:
        """Write one current value for an attribute, retiring weaker conflicts.

        A stronger current fact (higher confidence) is never retired by a
        weaker incoming one: a nightly guess at 0.7 cannot overwrite what the
        owner said explicitly, or a correction.
        """
        attribute = re.sub(r"\s+", " ", attribute.strip().lower())
        value = value.strip()
        if not attribute or not value:
            raise ValueError("attribute and value are required")
        confidence = max(0.0, min(1.0, float(confidence)))
        with self._write() as conn:
            rows = conn.execute(
                """
                SELECT id, value, source, confidence FROM facts
                WHERE entity_id = ? AND lower(attribute) = ? AND valid_to IS NULL
                ORDER BY id
                """,
                (entity_id, attribute),
            ).fetchall()
            for row in rows:
                if row["value"] == value:
                    return row["id"], False
            stronger = [row for row in rows if row["confidence"] > confidence]
            if stronger:
                return stronger[0]["id"], False
            for row in rows:
                conn.execute(
                    "UPDATE facts SET valid_to = datetime('now') WHERE id = ?",
                    (row["id"],),
                )
            cur = conn.execute(
                """
                INSERT INTO facts (entity_id, attribute, value, source, confidence)
                VALUES (?, ?, ?, ?, ?)
                """,
                (entity_id, attribute, value, source, confidence),
            )
            return cur.lastrowid, True

    # -- relations (graph memory) ---------------------------------------------

    def _entity_id(self, entity: str | int) -> int | None:
        """Resolve an id, name or alias to a canonical entity id."""
        if isinstance(entity, int):
            row = self.conn.execute(
                "SELECT id FROM entities WHERE id = ?", (entity,)
            ).fetchone()
            return row["id"] if row else None
        name = str(entity or "").strip()
        return self.resolve(name) if name else None

    @staticmethod
    def _relation_row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "source_entity_id": row["source_entity_id"],
            "target_entity_id": row["target_entity_id"],
            "source": row["source_name"],
            "target": row["target_name"],
            "relation_type": row["relation_type"],
            "attributes": _relation_attributes(row["attributes"]),
            "confidence": row["confidence"],
            "origin": row["origin"],
            "agent_id": row["agent_id"],
            "valid_from": row["valid_from"],
            "valid_to": row["valid_to"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "retired": row["valid_to"] is not None,
        }

    def add_relation(
        self,
        source_entity: str | int,
        target_entity: str | int,
        relation_type: str,
        *,
        attributes: Mapping[str, object] | None = None,
        confidence: float = 1.0,
        origin: str = "explicit",
        agent_id: str = "hera",
    ) -> tuple[int, bool]:
        """Record one current edge, deduplicating equal claims.

        Returns ``(id, changed)``. Confidence precedence mirrors facts: a weaker
        incoming claim is ignored, a stronger one retires the current edge (the
        history stays queryable through ``valid_to``), and an equal-confidence
        claim with different attributes keeps the first-written edge. Entities
        must already exist; this method never invents a node.
        """
        source_id = self._entity_id(source_entity)
        if source_id is None:
            raise KeyError(source_entity)
        target_id = self._entity_id(target_entity)
        if target_id is None:
            raise KeyError(target_entity)
        if source_id == target_id:
            raise ValueError("a relation needs two different entities")
        relation_type = _normalize_relation_type(relation_type)
        payload = _normalize_relation_attributes(attributes)
        confidence = float(confidence)
        if not math.isfinite(confidence):
            raise ValueError("confidence must be a finite number")
        confidence = max(0.0, min(1.0, confidence))
        origin = " ".join(str(origin or "explicit").split())[:64] or "explicit"
        agent_id = " ".join(str(agent_id or "hera").split())[:64].lower() or "hera"
        with self._write() as conn:
            row = conn.execute(
                "SELECT id, attributes, confidence FROM relations "
                "WHERE source_entity_id = ? AND target_entity_id = ? "
                "AND relation_type = ? AND agent_id = ? AND valid_to IS NULL",
                (source_id, target_id, relation_type, agent_id),
            ).fetchone()
            if row is not None:
                if row["attributes"] == payload:
                    if confidence <= row["confidence"]:
                        return row["id"], False
                    conn.execute(
                        "UPDATE relations SET confidence = ?, origin = ?, "
                        "updated_at = datetime('now') WHERE id = ?",
                        (confidence, origin, row["id"]),
                    )
                    return row["id"], True
                if row["confidence"] >= confidence:
                    return row["id"], False
                conn.execute(
                    "UPDATE relations SET valid_to = datetime('now'), "
                    "updated_at = datetime('now') WHERE id = ?",
                    (row["id"],),
                )
            cur = conn.execute(
                "INSERT INTO relations (source_entity_id, target_entity_id, "
                "relation_type, attributes, confidence, origin, agent_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    source_id,
                    target_id,
                    relation_type,
                    payload,
                    confidence,
                    origin,
                    agent_id,
                ),
            )
            return cur.lastrowid, True

    def retire_relation(self, relation_id: int, *, agent_id: str | None = None) -> bool:
        """Retire the current edge instead of deleting its history."""
        sql = (
            "UPDATE relations SET valid_to = datetime('now'), "
            "updated_at = datetime('now') WHERE id = ? AND valid_to IS NULL"
        )
        params: list[object] = [relation_id]
        if agent_id:
            sql += " AND agent_id = ?"
            params.append(" ".join(str(agent_id).split())[:64].lower())
        with self._write() as conn:
            return conn.execute(sql, params).rowcount > 0

    def delete_relation(self, relation_id: int, *, agent_id: str | None = None) -> bool:
        """Forget one edge outright (owner request), history included."""
        sql = "DELETE FROM relations WHERE id = ?"
        params: list[object] = [relation_id]
        if agent_id:
            sql += " AND agent_id = ?"
            params.append(" ".join(str(agent_id).split())[:64].lower())
        with self._write() as conn:
            return conn.execute(sql, params).rowcount > 0

    def get_relation(self, relation_id: int) -> dict | None:
        row = self.conn.execute(
            f"{_RELATION_SELECT} WHERE r.id = ?", (relation_id,)
        ).fetchone()
        return self._relation_row(row) if row else None

    def relations_list(
        self,
        *,
        entity: str | int | None = None,
        direction: str = "both",
        relation_type: str | None = None,
        agent_id: str | None = None,
        include_retired: bool = False,
        min_confidence: float = 0.0,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """List edges in one direction, newest and strongest first.

        Every filter and the page size are bounded; an unknown entity yields an
        empty list rather than an error. ``agent_id`` scopes the graph exactly
        like journal recall: another agent's edges are never returned.
        """
        if direction not in {"out", "in", "both"}:
            raise ValueError("direction must be out, in or both")
        limit = max(1, min(int(limit), RELATION_LIMIT_MAX))
        offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[object] = []
        if not include_retired:
            clauses.append("r.valid_to IS NULL")
        if relation_type:
            clauses.append("r.relation_type = ?")
            params.append(_normalize_relation_type(relation_type))
        if agent_id:
            clauses.append("r.agent_id = ?")
            params.append(" ".join(str(agent_id).split())[:64].lower())
        min_confidence = max(0.0, min(1.0, float(min_confidence)))
        if min_confidence > 0:
            clauses.append("r.confidence >= ?")
            params.append(min_confidence)
        if entity is not None:
            entity_id = self._entity_id(entity)
            if entity_id is None:
                return []
            if direction == "out":
                clauses.append("r.source_entity_id = ?")
                params.append(entity_id)
            elif direction == "in":
                clauses.append("r.target_entity_id = ?")
                params.append(entity_id)
            else:
                clauses.append(
                    "(r.source_entity_id = ? OR r.target_entity_id = ?)"
                )
                params.extend([entity_id, entity_id])
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"{_RELATION_SELECT}{where} "
            "ORDER BY (r.valid_to IS NOT NULL) ASC, r.confidence DESC, r.id DESC "
            "LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return [self._relation_row(row) for row in rows]

    @staticmethod
    def format_relation(relation: dict) -> str:
        details = relation.get("attributes") or {}
        suffix = ""
        if details:
            suffix = " [" + ", ".join(
                f"{key}={value}" for key, value in sorted(details.items())
            ) + "]"
        confidence = float(relation.get("confidence") or 0.0)
        line = (
            f"{relation['source']} —{relation['relation_type']}→ "
            f"{relation['target']} (confidence {confidence:.2f}, "
            f"{relation['origin']}){suffix}"
        )
        return line[:300] + ("…" if len(line) > 300 else "")

    def graph_recall(
        self,
        question: str,
        *,
        agent_id: str | None = None,
        limit: int = 2,
        min_confidence: float = 0.3,
    ) -> list[str]:
        """Stored edges whose endpoint name or alias matches the question.

        This is a lexical lookup over rows that already exist: no transitive
        expansion, no inference, and no generated claim. It is bounded by
        ``RELATION_LIMIT_MAX`` and returns rendered lines ready for a prompt.
        """
        limit = max(1, min(int(limit), 5))
        tokens = _relation_tokens(question)
        if not tokens:
            return []
        scope = None
        if agent_id:
            scope = " ".join(str(agent_id).split())[:64].lower()
        rows = self.relations_list(
            agent_id=scope,
            min_confidence=min_confidence,
            limit=RELATION_LIMIT_MAX,
        )
        if not rows:
            return []
        entity_ids = {
            row["source_entity_id"] for row in rows
        } | {row["target_entity_id"] for row in rows}
        placeholders = ",".join("?" for _ in entity_ids)
        alias_rows = self.conn.execute(
            f"SELECT entity_id, alias FROM aliases "
            f"WHERE entity_id IN ({placeholders})",
            list(entity_ids),
        ).fetchall()
        aliases: dict[int, list[str]] = {}
        for row in alias_rows:
            aliases.setdefault(row["entity_id"], []).append(row["alias"])
        scored: list[tuple[int, float, int, dict]] = []
        for row in rows:
            names = [row["source"], row["target"]]
            names.extend(aliases.get(row["source_entity_id"], ()))
            names.extend(aliases.get(row["target_entity_id"], ()))
            name_tokens: set[str] = set()
            for name in names:
                name_tokens |= _relation_tokens(name)
            # The relation type is part of the stored claim ("sister_of"), so a
            # question about "my sister" can match the edge without inference.
            name_tokens |= _relation_tokens(row["relation_type"])
            overlap = tokens & name_tokens
            if not overlap:
                continue
            scored.append((len(overlap), row["confidence"], row["id"], row))
        scored.sort(key=lambda item: (-item[0], -item[1], -item[2]))
        return [self.format_relation(row) for _, _, _, row in scored[:limit]]

    def relations_compact(
        self,
        *,
        retired_keep_days: int = RELATION_RETIRED_KEEP_DAYS,
        stale_confidence: float | None = None,
        stale_days: int = 180,
        agent_ids: Collection[str] | None = None,
        limit: int = RELATION_LIMIT_MAX,
        dry_run: bool = True,
    ) -> dict:
        """Bound the graph: purge old retired edges, optionally retire stale ones.

        Current explicit edges are never touched. Stale retirement is opt-in via
        ``stale_confidence`` and only applies to non-explicit origins, so a
        nightly guess ages out while the owner's own claims do not.
        """
        limit = max(0, min(int(limit), RELATION_LIMIT_MAX))
        keep_days = max(0, int(retired_keep_days))
        threshold = None
        if stale_confidence is not None:
            threshold = max(0.0, min(1.0, float(stale_confidence)))
        agents = sorted(
            {
                " ".join(str(agent).split())[:64].lower()
                for agent in (agent_ids or ())
                if str(agent).strip()
            }
        )
        agent_clause = ""
        agent_params: list[object] = []
        if agents:
            placeholders = ",".join("?" for _ in agents)
            agent_clause = f" AND agent_id IN ({placeholders})"
            agent_params = list(agents)

        def candidates(conn: sqlite3.Connection) -> tuple[list[int], list[int]]:
            if limit == 0:
                return [], []
            retired = [
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM relations WHERE valid_to IS NOT NULL "
                    "AND valid_to < datetime('now', ?)" + agent_clause +
                    " ORDER BY valid_to LIMIT ?",
                    [f"-{keep_days} days", *agent_params, limit],
                ).fetchall()
            ]
            stale: list[int] = []
            remaining = limit - len(retired)
            if threshold is not None and remaining > 0:
                stale = [
                    row["id"]
                    for row in conn.execute(
                        "SELECT id FROM relations WHERE valid_to IS NULL "
                        "AND origin != 'explicit' AND confidence < ? "
                        "AND created_at < datetime('now', ?)" + agent_clause +
                        " ORDER BY id LIMIT ?",
                        [
                            threshold,
                            f"-{max(1, int(stale_days))} days",
                            *agent_params,
                            remaining,
                        ],
                    ).fetchall()
                ]
            return retired, stale

        result = {
            "retired": 0,
            "deleted": 0,
            "dry_run": dry_run,
            "retired_keep_days": keep_days,
            "stale_confidence": threshold,
            "stale_days": max(1, int(stale_days)),
            "agent_ids": agents or None,
        }
        if dry_run:
            retired, stale = candidates(self.conn)
            result["retired"] = len(stale)
            result["deleted"] = len(retired)
            return result
        with self._write() as conn:
            retired, stale = candidates(conn)
            if retired:
                placeholders = ",".join("?" for _ in retired)
                conn.execute(
                    f"DELETE FROM relations WHERE id IN ({placeholders})", retired
                )
            if stale:
                placeholders = ",".join("?" for _ in stale)
                conn.execute(
                    f"UPDATE relations SET valid_to = datetime('now'), "
                    f"updated_at = datetime('now') WHERE id IN ({placeholders})",
                    stale,
                )
            result["retired"] = len(stale)
            result["deleted"] = len(retired)
            return result

    def ensure_entity(self, name: str, kind: str = "person") -> int:
        """Return the canonical id for a name, creating the entity if absent."""
        entity_id = self.resolve(name)
        if entity_id is None:
            entity_id = self.add_entity(name, kind)
            self.add_alias(entity_id, name)
        return entity_id

    def meta_get(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def meta_set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    def meta_delete(self, key: str) -> None:
        self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self.conn.commit()

    def meta_items(self, prefix: str = "") -> list[tuple[str, str]]:
        """Every metadata row whose key starts with ``prefix``."""
        rows = self.conn.execute(
            "SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key",
            (f"{prefix}%",),
        ).fetchall()
        return [(row["key"], row["value"]) for row in rows]

    # -- generated media ------------------------------------------------------

    def media_add(
        self,
        media_id: str,
        *,
        agent: str,
        prompt: str,
        alt: str,
        path: str,
        mime_type: str,
        bytes_count: int,
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO media "
            "(id, agent, prompt, alt, path, mime_type, bytes) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (media_id, agent, prompt, alt, path, mime_type, bytes_count),
        )
        self.conn.commit()

    def media_get(self, media_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT id, agent, prompt, alt, path, mime_type, bytes, created_at "
            "FROM media WHERE id = ?",
            (media_id,),
        ).fetchone()
        return dict(row) if row else None

    def media_list(self, limit: int = 20, agent: str | None = None) -> list[dict]:
        sql = (
            "SELECT id, agent, prompt, alt, mime_type, bytes, created_at FROM media "
            "WHERE (? IS NULL OR agent = ?) ORDER BY id DESC LIMIT ?"
        )
        rows = self.conn.execute(sql, (agent, agent, limit)).fetchall()
        return [dict(row) for row in rows]

    # -- documents and chunk retrieval ----------------------------------------

    @staticmethod
    def _title_for(filename: str, title: str | None) -> str:
        if title is not None:
            cleaned = " ".join(title.split())[:200]
            if cleaned:
                return cleaned
        stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
        return (" ".join(stem.split()) or filename)[:200]

    def document_add(self, filename: str, agent: str = "hera", title: str | None = None) -> str:
        document_id = uuid.uuid4().hex
        with self._write() as conn:
            conn.execute(
                "INSERT INTO documents (id, filename, title, agent) VALUES (?, ?, ?, ?)",
                (document_id, filename, self._title_for(filename, title), agent),
            )
        return document_id

    @staticmethod
    def _check_vectors(
        chunks: list[str],
        vectors: list[list[float]] | None,
        model: str | None,
    ) -> None:
        if vectors is None:
            return
        if not model:
            raise ValueError("model is required when vectors are provided")
        if len(vectors) != len(chunks):
            raise ValueError("one vector is required per chunk")

    @staticmethod
    def _insert_vector(
        conn: sqlite3.Connection, chunk_id: int, model: str, vector: list[float]
    ) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO document_chunk_embeddings (chunk_id, model, vector) "
            "VALUES (?, ?, ?)",
            (chunk_id, model, json.dumps(vector)),
        )

    def document_create(
        self,
        filename: str,
        chunks: list[str],
        *,
        agent: str = "hera",
        title: str | None = None,
        vectors: list[list[float]] | None = None,
        model: str | None = None,
    ) -> str:
        """Create a document and index its chunks as one atomic unit.

        Keyword rows, FTS entries and any chunk vectors are written in one
        transaction, so a failure part-way through leaves no half-indexed
        document behind.
        """
        if not chunks:
            raise ValueError("chunks are required")
        self._check_vectors(chunks, vectors, model)
        document_id = uuid.uuid4().hex
        with self._write() as conn:
            conn.execute(
                "INSERT INTO documents (id, filename, title, agent) VALUES (?, ?, ?, ?)",
                (document_id, filename, self._title_for(filename, title), agent),
            )
            for index, text in enumerate(chunks):
                cur = conn.execute(
                    "INSERT INTO document_chunks (document_id, chunk_index, text) "
                    "VALUES (?, ?, ?)",
                    (document_id, index, text),
                )
                conn.execute(
                    "INSERT INTO document_chunks_fts (rowid, text) VALUES (?, ?)",
                    (cur.lastrowid, text),
                )
                if vectors is not None and model is not None:
                    self._insert_vector(conn, cur.lastrowid, model, vectors[index])
        return document_id

    def document_add_chunks(
        self,
        document_id: str,
        chunks: list[str],
        *,
        vectors: list[list[float]] | None = None,
        model: str | None = None,
    ) -> int:
        self._check_vectors(chunks, vectors, model)
        with self._write() as conn:
            for index, text in enumerate(chunks):
                cur = conn.execute(
                    "INSERT INTO document_chunks (document_id, chunk_index, text) VALUES (?, ?, ?)",
                    (document_id, index, text),
                )
                conn.execute(
                    "INSERT INTO document_chunks_fts (rowid, text) VALUES (?, ?)",
                    (cur.lastrowid, text),
                )
                if vectors is not None and model is not None:
                    self._insert_vector(conn, cur.lastrowid, model, vectors[index])
        return len(chunks)

    def document_search(
        self,
        question: str,
        *,
        limit: int = 3,
        agent: str | None = None,
    ) -> list[dict]:
        tokens = [token for token in _WORDS.findall(question.lower()) if token not in _STOPWORDS]
        if not tokens:
            return []
        query = " OR ".join(f'"{token}"' for token in tokens)
        sql = """
            SELECT c.id, c.document_id, c.chunk_index, c.text, d.filename, d.title, d.agent,
                   bm25(document_chunks_fts) AS score
            FROM document_chunks_fts
            JOIN document_chunks c ON c.id = document_chunks_fts.rowid
            JOIN documents d ON d.id = c.document_id
            WHERE document_chunks_fts MATCH ?
        """
        params: list[object] = [query]
        if agent:
            sql += " AND d.agent = ?"
            params.append(agent)
        sql += " ORDER BY score ASC, c.id DESC LIMIT ?"
        params.append(limit)
        try:
            rows = self.conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []
        return [dict(row) for row in rows]

    def document_list(self, limit: int = 50, agent: str | None = None) -> list[dict]:
        sql = (
            "SELECT d.id, d.filename, d.title, d.agent, d.created_at, "
            "COUNT(c.id) AS chunks "
            "FROM documents d LEFT JOIN document_chunks c ON c.document_id = d.id "
            "WHERE (? IS NULL OR d.agent = ?) GROUP BY d.id ORDER BY d.rowid DESC LIMIT ?"
        )
        rows = self.conn.execute(sql, (agent, agent, limit)).fetchall()
        return [dict(row) for row in rows]

    def document_get(self, document_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT d.id, d.filename, d.title, d.agent, d.created_at, "
            "COUNT(c.id) AS chunks "
            "FROM documents d LEFT JOIN document_chunks c ON c.document_id = d.id "
            "WHERE d.id = ? GROUP BY d.id",
            (document_id,),
        ).fetchone()
        return dict(row) if row else None

    def document_text(self, document_id: str, *, max_chars: int = 20_000) -> str | None:
        """The stored chunks of one document, for a follow-up question."""
        rows = self.conn.execute(
            "SELECT text FROM document_chunks WHERE document_id = ? ORDER BY chunk_index",
            (document_id,),
        ).fetchall()
        if not rows:
            return None
        return "\n\n".join(row["text"] for row in rows)[: max(1, max_chars)]

    def document_delete(self, document_id: str) -> bool:
        with self._write() as conn:
            exists = conn.execute(
                "SELECT 1 FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            if exists is None:
                return False
            rows = conn.execute(
                "SELECT id FROM document_chunks WHERE document_id = ?", (document_id,)
            ).fetchall()
            for row in rows:
                conn.execute("DELETE FROM document_chunks_fts WHERE rowid = ?", (row["id"],))
            # Chunk vectors go with the chunks through ON DELETE CASCADE.
            conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return True

    def document_embedding_put(
        self, chunk_id: int, model: str, vector: list[float]
    ) -> None:
        with self._write() as conn:
            self._insert_vector(conn, chunk_id, model, vector)

    def document_embeddings_put(
        self, model: str, vectors: list[tuple[int, list[float]]]
    ) -> None:
        """Store a batch of chunk vectors atomically."""
        if not vectors:
            return
        with self._write() as conn:
            for chunk_id, vector in vectors:
                self._insert_vector(conn, chunk_id, model, vector)

    def document_chunk_unembedded(
        self, model: str, limit: int = 50, *, after_id: int = 0
    ) -> list[dict]:
        """Chunks with no vector for *model*, ordered for a stable backfill cursor."""
        rows = self.conn.execute(
            """
            SELECT c.id, c.document_id, c.chunk_index, c.text
            FROM document_chunks c
            LEFT JOIN document_chunk_embeddings e
              ON e.chunk_id = c.id AND e.model = ?
            WHERE e.chunk_id IS NULL AND c.id > ?
            ORDER BY c.id LIMIT ?
            """,
            (model, int(after_id), max(1, int(limit))),
        ).fetchall()
        return [dict(row) for row in rows]

    def document_embedding_count(self, model: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM document_chunk_embeddings WHERE model = ?",
            (model,),
        ).fetchone()
        return int(row["n"]) if row else 0

    def document_vector_candidates(
        self,
        vector: list[float],
        model: str,
        *,
        k: int = 20,
        min_score: float = 0.25,
        agent: str | None = None,
    ) -> list[dict]:
        """Chunks with a cosine score at or above *min_score* for one model."""
        if not vector or not all(math.isfinite(value) for value in vector):
            return []
        sql = (
            "SELECT c.id, c.document_id, c.chunk_index, c.text, d.filename, "
            "d.title, d.agent, e.vector FROM document_chunk_embeddings e "
            "JOIN document_chunks c ON c.id = e.chunk_id "
            "JOIN documents d ON d.id = c.document_id "
            "WHERE e.model = ?"
        )
        params: list[object] = [model]
        if agent:
            sql += " AND d.agent = ?"
            params.append(agent)
        rows = self.conn.execute(sql, params).fetchall()
        query_norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        scored: list[dict] = []
        for row in rows:
            try:
                other = [float(value) for value in json.loads(row["vector"])]
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if len(other) != len(vector) or not all(math.isfinite(value) for value in other):
                continue
            other_norm = math.sqrt(sum(value * value for value in other)) or 1.0
            score = sum(a * b for a, b in zip(vector, other, strict=True)) / (
                query_norm * other_norm
            )
            if score < min_score:
                continue
            scored.append(
                {
                    "id": row["id"],
                    "document_id": row["document_id"],
                    "chunk_index": row["chunk_index"],
                    "text": row["text"],
                    "filename": row["filename"],
                    "title": row["title"],
                    "agent": row["agent"],
                    "vector_score": score,
                }
            )
        scored.sort(key=lambda item: (item["vector_score"], item["id"]), reverse=True)
        return scored[: max(1, int(k))]

    def document_hybrid_search(
        self,
        question: str,
        *,
        limit: int = 3,
        agent: str | None = None,
        query_vector: list[float] | None = None,
        model: str | None = None,
        min_score: float = 0.25,
        pool: int | None = None,
    ) -> list[dict]:
        """Rank chunks by reciprocal rank fusion of BM25 and cosine.

        Without a usable query vector this degrades to the keyword ranking, so
        a missing or broken embedder never breaks document retrieval. Exact
        duplicate chunk text is collapsed after fusion.
        """
        limit = max(1, int(limit))
        pool = pool if pool and pool > 0 else min(100, max(10, limit * 8))
        fts_rows = self.document_search(question, limit=pool, agent=agent)
        vector_rows: list[dict] = []
        if query_vector and model:
            try:
                vector_rows = self.document_vector_candidates(
                    query_vector, model, k=pool, min_score=min_score, agent=agent
                )
            except sqlite3.OperationalError:
                vector_rows = []
        if not fts_rows and not vector_rows:
            return []
        if not vector_rows:
            for row in fts_rows:
                row["fts_score"] = row.get("score")
                row["vector_score"] = None
            return fts_rows[:limit]

        merged: dict[int, dict] = {}
        fused: dict[int, float] = {}
        for rank, row in enumerate(fts_rows, 1):
            item = dict(row)
            item["fts_score"] = item.pop("score", None)
            item["vector_score"] = None
            merged[row["id"]] = item
            fused[row["id"]] = 1.0 / (60 + rank)
        for rank, row in enumerate(vector_rows, 1):
            existing = merged.get(row["id"])
            if existing is None:
                item = dict(row)
                item["fts_score"] = None
                merged[row["id"]] = item
            else:
                existing["vector_score"] = row["vector_score"]
            fused[row["id"]] = fused.get(row["id"], 0.0) + 1.0 / (60 + rank)

        results: list[dict] = []
        seen: set[str] = set()
        for chunk_id in sorted(fused, key=lambda key: (-fused[key], -key)):
            item = merged[chunk_id]
            key = " ".join(item["text"].lower().split())
            if key in seen:
                continue
            seen.add(key)
            item["score"] = fused[chunk_id]
            results.append(item)
            if len(results) >= limit:
                break
        return results

    # -- commitments (memory of the future) -----------------------------------

    def commitment_add(
        self, text: str, due_at: str | None = None, recurrence: str | None = None
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO commitments (text, due_at, recurrence) VALUES (?, ?, ?)",
            (text, due_at, recurrence),
        )
        self.conn.commit()
        return cur.lastrowid

    def commitment_list(self, status: str = "open") -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, text, due_at, recurrence, status FROM commitments WHERE status = ? ORDER BY id",
            (status,),
        ).fetchall()
        return [dict(r) for r in rows]

    def commitment_complete(self, commitment_id: int) -> None:
        self.conn.execute(
            "UPDATE commitments SET status = 'done' WHERE id = ?", (commitment_id,)
        )
        self.conn.commit()

    def commitment_reschedule(self, commitment_id: int, due_at: str) -> None:
        self.conn.execute(
            "UPDATE commitments SET due_at = ? WHERE id = ?", (due_at, commitment_id)
        )
        self.conn.commit()

    def commitment_get(self, commitment_id: int) -> dict | None:
        row = self.conn.execute(
            "SELECT id, text, due_at, recurrence, status FROM commitments WHERE id = ?",
            (commitment_id,),
        ).fetchone()
        return dict(row) if row else None

    def commitment_due(self, now_iso: str) -> list[dict]:
        """Open commitments whose due_at is at or before now (one-off only)."""
        rows = self.conn.execute(
            """
            SELECT id, text, due_at, recurrence, status FROM commitments
            WHERE status = 'open' AND due_at IS NOT NULL AND due_at <= ?
            ORDER BY due_at
            """,
            (now_iso,),
        ).fetchall()
        return [dict(r) for r in rows]

    def profile(self, entity: str = "user") -> list[Fact]:
        """Current facts for an entity, resolved through aliases."""
        entity_id = self.resolve(entity)
        if entity_id is None:
            return []
        return self.current_facts(entity_id)

    def export_owner(
        self,
        *,
        journal_limit: int = 1000,
        include_chats: bool = False,
        chat_limit: int = 400,
    ) -> dict:
        """Everything the owner's memory holds, as portable JSON data.

        Scratch-agent journal rows are omitted: they are working notes, not
        personal memory. Facts include retired history so an export is a full
        record rather than just the current view.
        """
        journal_limit = max(1, min(int(journal_limit), 5000))
        chat_limit = max(1, min(int(chat_limit), 2000))
        scratch = tuple(scratch_agent_ids())
        placeholders = ",".join("?" for _ in scratch) or "''"
        facts = self.conn.execute(
            """
            SELECT f.id, e.name AS entity, f.attribute, f.value, f.source,
                   f.confidence, f.valid_from, f.valid_to
            FROM facts f JOIN entities e ON e.id = f.entity_id
            ORDER BY f.id
            """
        ).fetchall()
        aliases = self.conn.execute(
            """
            SELECT e.name AS entity, a.alias FROM aliases a
            JOIN entities e ON e.id = a.entity_id ORDER BY a.id
            """
        ).fetchall()
        journal = self.conn.execute(
            f"""
            SELECT id, agent_id, entry, importance, recall_count, created_at
            FROM journal WHERE agent_id NOT IN ({placeholders})
            ORDER BY id DESC LIMIT ?
            """,
            [*scratch, journal_limit],
        ).fetchall()
        commitments = self.conn.execute(
            "SELECT id, text, due_at, recurrence, status, created_at "
            "FROM commitments ORDER BY id"
        ).fetchall()
        media = self.conn.execute(
            "SELECT id, agent, prompt, alt, mime_type, bytes, created_at "
            "FROM media ORDER BY id"
        ).fetchall()
        relation_placeholders = ",".join("?" for _ in scratch) or "''"
        relations = self.conn.execute(
            f"""
            SELECT r.id, s.name AS source, t.name AS target, r.relation_type,
                   r.attributes, r.confidence, r.origin, r.agent_id,
                   r.valid_from, r.valid_to, r.created_at, r.updated_at
            FROM relations r
            JOIN entities s ON s.id = r.source_entity_id
            JOIN entities t ON t.id = r.target_entity_id
            WHERE r.agent_id NOT IN ({relation_placeholders})
            ORDER BY r.id LIMIT ?
            """,
            [*scratch, RELATION_EXPORT_LIMIT],
        ).fetchall()
        data: dict = {
            "exported_at": datetime.now(UTC).isoformat(),
            "facts": [dict(row) for row in facts],
            "aliases": [dict(row) for row in aliases],
            "relations": [
                {**dict(row), "attributes": _relation_attributes(row["attributes"])}
                for row in relations
            ],
            "journal": [dict(row) for row in reversed(journal)],
            "documents": self.document_list(limit=500),
            "commitments": [dict(row) for row in commitments],
            "media": [dict(row) for row in media],
            "scratch_agents_excluded": sorted(scratch),
        }
        if include_chats:
            chats = []
            for session in self.sessions(limit=chat_limit):
                chats.append(
                    {
                        "session_id": session["session_id"],
                        "title": session["title"],
                        "messages": self.conversation(
                            str(session["session_id"]), limit=chat_limit
                        ),
                    }
                )
            data["chats"] = chats
        return data

    # -- journal and recall ----------------------------------------------------

    def journal_add(self, entry: str, agent_id: str = "hera", *, importance: float = 0.5) -> int:
        importance = max(0.0, min(1.0, float(importance)))
        with self._write() as conn:
            cur = conn.execute(
                "INSERT INTO journal (agent_id, entry, importance) VALUES (?, ?, ?)",
                (agent_id, entry, importance),
            )
            # Keep the FTS index in step with the single write path.
            conn.execute(
                "INSERT INTO journal_fts (rowid, entry) VALUES (?, ?)",
                (cur.lastrowid, entry),
            )
            return cur.lastrowid

    def journal_since(self, cursor: int, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, agent_id, entry FROM journal WHERE id > ? ORDER BY id LIMIT ?",
            (cursor, limit),
        ).fetchall()
        return [
            {"id": r["id"], "agent_id": r["agent_id"], "entry": r["entry"]} for r in rows
        ]

    def journal_recent(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, agent_id, entry, importance, recall_count, created_at "
            "FROM journal ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def journal_delete(self, journal_id: int) -> bool:
        """Forget one journal row, its keyword index entry and its vector."""
        with self._write() as conn:
            cur = conn.execute("DELETE FROM journal WHERE id = ?", (journal_id,))
            if cur.rowcount == 0:
                return False
            conn.execute("DELETE FROM journal_fts WHERE rowid = ?", (journal_id,))
            conn.execute(
                "DELETE FROM journal_embeddings WHERE journal_id = ?", (journal_id,)
            )
            return True

    def journal_compact(
        self,
        *,
        keep_days: int | None = None,
        keep_recent: int = JOURNAL_KEEP_RECENT,
        agent_ids: Collection[str] | None = None,
        limit: int = JOURNAL_COMPACT_LIMIT,
        dry_run: bool = True,
    ) -> dict:
        """Drop low-value journal rows that the durable record does not need.

        Retention never touches explicit memories, high-importance rows, the
        newest ``keep_recent`` rows, or anything the fact extractor has not
        mined yet (``id > extract_cursor``). Facts, messages, documents and
        media are untouched; only scratchpad rows, and their derived FTS and
        vector entries, are removed.
        """
        keep_recent = max(0, int(keep_recent))
        limit = max(1, int(limit))
        cursor_row = self.conn.execute(
            "SELECT value FROM meta WHERE key = ?", (EXTRACT_CURSOR_KEY,)
        ).fetchone()
        try:
            extract_cursor = int(cursor_row["value"]) if cursor_row else 0
        except (TypeError, ValueError):
            extract_cursor = 0
        clauses = [
            "id <= ?",
            f"NOT {DURABLE_SQL}",
            "id NOT IN (SELECT id FROM journal ORDER BY id DESC LIMIT ?)",
        ]
        params: list[object] = [extract_cursor, keep_recent]
        if keep_days is not None and keep_days > 0:
            clauses.append("created_at < datetime('now', ?)")
            params.append(f"-{int(keep_days)} days")
        if agent_ids:
            placeholders = ",".join("?" for _ in agent_ids)
            clauses.append(f"agent_id IN ({placeholders})")
            params.extend(agent_ids)
        where = " AND ".join(clauses)
        rows = self.conn.execute(
            f"SELECT id, agent_id, entry FROM journal WHERE {where} ORDER BY id LIMIT ?",
            [*params, limit],
        ).fetchall()
        result = {
            "candidates": len(rows),
            "deleted": 0,
            "dry_run": dry_run,
            "keep_days": keep_days,
            "keep_recent": keep_recent,
            "agent_ids": sorted(agent_ids) if agent_ids else None,
            "extract_cursor": extract_cursor,
        }
        if dry_run or not rows:
            return result
        ids = [row["id"] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        with self._write() as conn:
            conn.execute(f"DELETE FROM journal_fts WHERE rowid IN ({placeholders})", ids)
            conn.execute(
                f"DELETE FROM journal_embeddings WHERE journal_id IN ({placeholders})", ids
            )
            conn.execute(f"DELETE FROM journal WHERE id IN ({placeholders})", ids)
        result["deleted"] = len(ids)
        return result

    @staticmethod
    def format_recall(candidate: RecallCandidate) -> str:
        entry = candidate.entry
        if len(entry) > 300:
            entry = entry[:300] + "…"
        return f"[{_date_prefix(candidate.created_at)}] {entry}"

    def fts_candidates(
        self,
        question: str,
        *,
        agent_id: str | None = None,
        exclude_agents: Collection[str] | None = None,
        limit: int = 50,
    ) -> list[RecallCandidate]:
        tokens = [t for t in _WORDS.findall(question.lower()) if t not in _STOPWORDS]
        if not tokens:
            return []
        query = " OR ".join(f'"{token}"' for token in tokens)
        sql = """
            SELECT j.id, j.agent_id, j.entry, j.created_at, j.importance, j.recall_count,
                   bm25(journal_fts) AS fts_score
            FROM journal_fts
            JOIN journal j ON j.id = journal_fts.rowid
            WHERE journal_fts MATCH ?
        """
        params: list[object] = [query]
        if agent_id:
            sql += " AND j.agent_id = ?"
            params.append(agent_id)
        if exclude_agents:
            placeholders = ",".join("?" for _ in exclude_agents)
            sql += f" AND j.agent_id NOT IN ({placeholders})"
            params.extend(exclude_agents)
        sql += " ORDER BY fts_score ASC, j.id DESC LIMIT ?"
        params.append(limit)
        try:
            rows = self.conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []
        return [
            RecallCandidate(
                journal_id=row["id"],
                agent_id=row["agent_id"],
                entry=row["entry"],
                created_at=row["created_at"],
                importance=row["importance"],
                recall_count=row["recall_count"],
                fts_score=float(row["fts_score"]),
            )
            for row in rows
        ]

    def recall(
        self,
        question: str,
        limit: int = 2,
        agent_id: str | None = None,
        *,
        include_relations: bool = True,
    ) -> list[str]:
        """Dated keyword recall, plus stored relations when they match.

        The relation lines come from ``graph_recall`` and are exact stored
        edges, so a turn can mention who or what is connected without the model
        inventing a graph. Journal hits keep their old order and count; edges
        are appended, never substituted.
        """
        if limit <= 0:
            return []
        hits = [
            self.format_recall(candidate)
            for candidate in self.fts_candidates(question, agent_id=agent_id, limit=limit * 8)[:limit]
        ]
        if include_relations:
            for line in self.graph_recall(question, agent_id=agent_id, limit=limit):
                if line not in hits:
                    hits.append(line)
        return hits

    # -- semantic recall -------------------------------------------------------

    def embedding_put(self, journal_id: int, model: str, vector: list[float]) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO journal_embeddings (journal_id, model, vector) "
            "VALUES (?, ?, ?)",
            (journal_id, model, json.dumps(vector)),
        )
        self.conn.commit()

    def journal_unembedded(
        self, model: str, limit: int = 50, *, exclude_agents: Collection[str] | None = None
    ) -> list[dict]:
        sql = """
            SELECT j.id, j.entry FROM journal j
            LEFT JOIN journal_embeddings e
              ON e.journal_id = j.id AND e.model = ?
            WHERE e.journal_id IS NULL
        """
        params: list[object] = [model]
        if exclude_agents:
            placeholders = ",".join("?" for _ in exclude_agents)
            sql += f" AND j.agent_id NOT IN ({placeholders})"
            params.extend(exclude_agents)
        sql += " ORDER BY j.id LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [{"id": r["id"], "entry": r["entry"]} for r in rows]

    def embedding_candidates(
        self,
        vector: list[float],
        model: str,
        *,
        k: int = 50,
        min_score: float = 0.25,
        agent_id: str | None = None,
        exclude_agents: Collection[str] | None = None,
    ) -> list[RecallCandidate]:
        if not vector or not all(math.isfinite(value) for value in vector):
            return []
        sql = (
            "SELECT j.id, j.agent_id, j.entry, j.created_at, j.importance, "
            "j.recall_count, e.vector FROM journal_embeddings e "
            "JOIN journal j ON j.id = e.journal_id WHERE e.model = ?"
        )
        params: list[object] = [model]
        if agent_id:
            sql += " AND j.agent_id = ?"
            params.append(agent_id)
        if exclude_agents:
            placeholders = ",".join("?" for _ in exclude_agents)
            sql += f" AND j.agent_id NOT IN ({placeholders})"
            params.extend(exclude_agents)
        rows = self.conn.execute(sql, params).fetchall()
        query_norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        scored: list[RecallCandidate] = []
        for row in rows:
            try:
                other = [float(value) for value in json.loads(row["vector"])]
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if len(other) != len(vector) or not all(math.isfinite(value) for value in other):
                continue
            other_norm = math.sqrt(sum(value * value for value in other)) or 1.0
            score = sum(a * b for a, b in zip(vector, other, strict=True)) / (
                query_norm * other_norm
            )
            if score < min_score:
                continue
            scored.append(
                RecallCandidate(
                    journal_id=row["id"],
                    agent_id=row["agent_id"],
                    entry=row["entry"],
                    created_at=row["created_at"],
                    importance=row["importance"],
                    recall_count=row["recall_count"],
                    vector_score=score,
                    vector=other,
                )
            )
        scored.sort(key=lambda candidate: (candidate.vector_score or 0.0, candidate.journal_id), reverse=True)
        return scored[:k]

    def vectors_for(self, journal_ids: list[int], model: str) -> dict[int, list[float]]:
        if not journal_ids:
            return {}
        placeholders = ",".join("?" for _ in journal_ids)
        rows = self.conn.execute(
            f"SELECT journal_id, vector FROM journal_embeddings "
            f"WHERE model = ? AND journal_id IN ({placeholders})",
            [model, *journal_ids],
        ).fetchall()
        vectors: dict[int, list[float]] = {}
        for row in rows:
            try:
                vector = [float(value) for value in json.loads(row["vector"])]
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if vector and all(math.isfinite(value) for value in vector):
                vectors[row["journal_id"]] = vector
        return vectors

    def mark_recalled(self, journal_ids: list[int]) -> None:
        if not journal_ids:
            return
        placeholders = ",".join("?" for _ in journal_ids)
        self.conn.execute(
            f"UPDATE journal SET recall_count = recall_count + 1 WHERE id IN ({placeholders})",
            journal_ids,
        )
        self.conn.commit()

    def embedding_search(
        self,
        vector: list[float],
        model: str,
        k: int = 3,
        min_score: float = 0.25,
        agent_id: str | None = None,
    ) -> list[str]:
        """Compatibility wrapper for dated cosine search."""
        return [
            self.format_recall(candidate)
            for candidate in self.embedding_candidates(
                vector, model, k=k, min_score=min_score, agent_id=agent_id
            )
        ]

    # -- conversation history -------------------------------------------------

    def message_add(
        self,
        session_id: str,
        agent: str,
        role: str,
        content: str,
        media_id: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO messages (session_id, agent, role, content, media_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, agent, role, content, media_id),
        )
        self.conn.commit()
        return cur.lastrowid

    def recent_messages(
        self, session_id: str, limit: int = 20, agent: str | None = None, max_chars: int = 2000
    ) -> list[tuple[str, str]]:
        """Chronological (oldest first) recent history for a session.

        ``agent`` scopes the history to one agent's conversation: its own
        assistant turns plus the shared user turns. ``None`` returns everything.
        """
        if agent is None:
            rows = self.conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT role, content FROM messages
                WHERE session_id = ? AND (agent = ? OR agent = 'user')
                ORDER BY id DESC LIMIT ?
                """,
                (session_id, agent, limit),
            ).fetchall()
        kept = [(r["role"], r["content"][:max_chars]) for r in reversed(rows)]
        return kept

    def conversation(self, session_id: str, limit: int = 400) -> list[dict[str, object]]:
        """Newest ``limit`` messages, returned oldest first, with generated media."""
        rows = self.conn.execute(
            """
            SELECT * FROM (
                SELECT m.id, m.agent, m.role, m.content, m.created_at,
                       m.media_id AS media_id, media.mime_type AS media_type,
                       media.alt AS media_alt
                FROM messages m
                LEFT JOIN media ON media.id = m.media_id
                WHERE m.session_id = ?
                ORDER BY m.id DESC LIMIT ?
            )
            ORDER BY id ASC
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_chat(self, session_id: str) -> int:
        """Delete one conversation. Durable facts and documents are kept."""
        with self._write() as conn:
            cur = conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            return cur.rowcount

    def delete_message(self, message_id: int) -> bool:
        """Delete one message row; its media file is left to the media API."""
        with self._write() as conn:
            cur = conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
            return cur.rowcount > 0

    def sessions(self, limit: int = 60) -> list[dict[str, object]]:
        """Sessions ordered by activity, with a title and a message count.

        The title is the first user line of the conversation, which is what a
        person recognises a chat by. Sessions with no messages are omitted.
        """
        rows = self.conn.execute(
            """
            SELECT session_id,
                   COUNT(*) AS messages,
                   MIN(id) AS first_id,
                   MAX(created_at) AS last_at
            FROM messages
            GROUP BY session_id
            ORDER BY MAX(id) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        out: list[dict[str, object]] = []
        for row in rows:
            title_row = self.conn.execute(
                "SELECT content FROM messages WHERE id = ?",
                (row["first_id"],),
            ).fetchone()
            title = (title_row["content"] if title_row else "") or "New Chat"
            out.append(
                {
                    "session_id": row["session_id"],
                    "title": " ".join(str(title).split())[:60],
                    "messages": row["messages"],
                    "last_at": row["last_at"],
                }
            )
        return out

    def previous_session_context(
        self,
        current_session_id: str,
        *,
        limit: int = 1,
        max_chars: int = 1200,
    ) -> str | None:
        """A compact dated summary of sessions before the current one."""
        current = self.conn.execute(
            "SELECT MIN(id) AS first_id FROM messages WHERE session_id = ?",
            (current_session_id,),
        ).fetchone()
        if current is None or current["first_id"] is None:
            return None
        rows = self.conn.execute(
            """
            SELECT session_id, MAX(id) AS last_id, MAX(created_at) AS last_at
            FROM messages
            WHERE session_id != ?
            GROUP BY session_id
            HAVING MAX(id) < ?
            ORDER BY MAX(id) DESC
            LIMIT ?
            """,
            (current_session_id, current["first_id"], limit),
        ).fetchall()
        sections: list[str] = []
        for row in rows:
            recent = self.recent_messages(row["session_id"], limit=6, agent="hera", max_chars=400)
            if not recent:
                continue
            lines = [f"Previous session ({_date_prefix(row['last_at'])}):"]
            lines.extend(
                f"- {'You' if role == 'user' else 'Hera'}: {content}"
                for role, content in recent
            )
            sections.append("\n".join(lines))
        if not sections:
            return None
        return "\n\n".join(sections)[:max_chars]

    # -- outbound audit -------------------------------------------------------

    def outbound_record(
        self,
        *,
        lane: str,
        agent: str,
        model: str,
        question: str,
        answer_chars: int,
        ok: bool,
        seconds: float,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO outbound (lane, agent, model, question_sha, answer_chars, ok, seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lane,
                agent,
                model,
                hashlib.sha256(question.encode()).hexdigest(),
                answer_chars,
                1 if ok else 0,
                seconds,
            ),
        )
        self.conn.commit()
        return cur.lastrowid

    # -- approvals -------------------------------------------------------------

    def approval_request(
        self, tool: str, subject: str, *, ttl_seconds: int = 300, actor: str = "user"
    ) -> int:
        now = datetime.now(UTC)
        expires = (now + timedelta(seconds=ttl_seconds)).isoformat()
        cur = self.conn.execute(
            "INSERT INTO approvals (tool, subject, status, requested_at, expires_at, actor) "
            "VALUES (?, ?, 'pending', ?, ?, ?)",
            (tool, subject, now.isoformat(), expires, actor),
        )
        self.conn.commit()
        return cur.lastrowid

    def approval_get(self, approval_id: int) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        return dict(row) if row else None

    def approval_status(self, approval_id: int) -> str | None:
        row = self.conn.execute(
            "SELECT status, expires_at FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        if row is None:
            return None
        now = datetime.now(UTC).isoformat()
        if row["status"] == "pending" and row["expires_at"] and row["expires_at"] < now:
            self.conn.execute(
                "UPDATE approvals SET status='expired', resolved_at=? WHERE id=?",
                (now, approval_id),
            )
            self.conn.commit()
            return "expired"
        return row["status"]

    def approval_resolve(self, approval_id: int, decision: str) -> str | None:
        row = self.conn.execute(
            "SELECT status, expires_at FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        if row is None:
            return None
        if row["status"] != "pending":
            return row["status"]
        now = datetime.now(UTC).isoformat()
        if row["expires_at"] and row["expires_at"] < now:
            self.conn.execute(
                "UPDATE approvals SET status='expired', resolved_at=? WHERE id=?",
                (now, approval_id),
            )
            self.conn.commit()
            return "expired"
        status = "approved" if decision == "approve" else "denied"
        self.conn.execute(
            "UPDATE approvals SET status=?, resolved_at=? WHERE id=?",
            (status, now, approval_id),
        )
        self.conn.commit()
        return status

    def approvals_pending(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM approvals WHERE status = 'pending' ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out: list[dict] = []
        for row in rows:
            if self.approval_status(row["id"]) == "pending":
                out.append(dict(row))
        return out

    # -- audit (hash-chained) --------------------------------------------------

    def _last_hash(self) -> str:
        row = self.conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        return row["hash"] if row else GENESIS

    def audit_append(self, actor: str, action: str, subject: str) -> str:
        """Append one hash-chained record, atomically.

        The previous hash is read and the new link written under the same
        write lock, so two concurrent writers cannot fork the chain.
        """
        with self._write() as conn:
            prev = self._last_hash()
            ts = conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
            digest = hashlib.sha256(
                f"{prev}{ts}{actor}{action}{subject}".encode()
            ).hexdigest()
            conn.execute(
                "INSERT INTO audit (ts, actor, action, subject, prev_hash, hash) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (ts, actor, action, subject, prev, digest),
            )
            return digest

    def verify_audit_chain(self) -> bool:
        rows = self.conn.execute("SELECT * FROM audit ORDER BY id").fetchall()
        prev = GENESIS
        for row in rows:
            expect = hashlib.sha256(
                f"{prev}{row['ts']}{row['actor']}{row['action']}{row['subject']}".encode()
            ).hexdigest()
            if row["hash"] != expect or row["prev_hash"] != prev:
                return False
            prev = row["hash"]
        return True
