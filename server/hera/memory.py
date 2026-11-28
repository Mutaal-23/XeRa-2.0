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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

GENESIS = hashlib.sha256(b"xera-genesis").hexdigest()

_WORDS = re.compile(r"[a-zA-Z0-9]+")
_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "what", "when", "where", "which",
    "with", "this", "that", "then", "than", "them", "they", "have", "has", "had",
    "did", "does", "doing", "about", "your", "you", "its", "his", "her", "our",
    "out", "get", "got", "will", "would", "could", "should", "can", "just",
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

CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL DEFAULT 'hera',
    entry TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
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
    path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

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
        conn.commit()
        return conn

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
        self.conn.execute(
            "UPDATE facts SET valid_to = datetime('now') WHERE id = ?", (fact_id,)
        )
        self.conn.commit()

    def correct_fact(self, fact_id: int, new_value: str, source: str = "correction") -> int:
        """Retire the old fact and write the corrected one."""
        old = self.conn.execute(
            "SELECT entity_id, attribute FROM facts WHERE id = ?", (fact_id,)
        ).fetchone()
        if old is None:
            raise KeyError(fact_id)
        self.retire_fact(fact_id)
        return self.add_fact(old["entity_id"], old["attribute"], new_value, source=source)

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
        """Write one current value for an attribute, retiring conflicts."""
        attribute = re.sub(r"\s+", " ", attribute.strip().lower())
        value = value.strip()
        if not attribute or not value:
            raise ValueError("attribute and value are required")
        rows = self.conn.execute(
            """
            SELECT id, value FROM facts
            WHERE entity_id = ? AND lower(attribute) = ? AND valid_to IS NULL
            ORDER BY id
            """,
            (entity_id, attribute),
        ).fetchall()
        for row in rows:
            if row["value"] == value:
                return row["id"], False
        for row in rows:
            self.retire_fact(row["id"])
        return self.add_fact(entity_id, attribute, value, source, confidence), True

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

    # -- generated media ------------------------------------------------------

    def media_add(
        self,
        media_id: str,
        *,
        agent: str,
        prompt: str,
        path: str,
        mime_type: str,
        bytes_count: int,
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO media "
            "(id, agent, prompt, path, mime_type, bytes) VALUES (?, ?, ?, ?, ?, ?)",
            (media_id, agent, prompt, path, mime_type, bytes_count),
        )
        self.conn.commit()

    def media_get(self, media_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT id, agent, prompt, path, mime_type, bytes, created_at "
            "FROM media WHERE id = ?",
            (media_id,),
        ).fetchone()
        return dict(row) if row else None

    def media_list(self, limit: int = 20, agent: str | None = None) -> list[dict]:
        sql = (
            "SELECT id, agent, prompt, mime_type, bytes, created_at FROM media "
            "WHERE (? IS NULL OR agent = ?) ORDER BY id DESC LIMIT ?"
        )
        rows = self.conn.execute(sql, (agent, agent, limit)).fetchall()
        return [dict(row) for row in rows]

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

    # -- journal and recall ----------------------------------------------------

    def journal_add(self, entry: str, agent_id: str = "hera") -> int:
        cur = self.conn.execute(
            "INSERT INTO journal (agent_id, entry) VALUES (?, ?)", (agent_id, entry)
        )
        # Keep the FTS index in step with the single write path.
        self.conn.execute("INSERT INTO journal_fts (entry) VALUES (?)", (entry,))
        self.conn.commit()
        return cur.lastrowid

    def journal_since(self, cursor: int, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, entry FROM journal WHERE id > ? ORDER BY id LIMIT ?",
            (cursor, limit),
        ).fetchall()
        return [{"id": r["id"], "entry": r["entry"]} for r in rows]

    def journal_recent(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, agent_id, entry, created_at FROM journal ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def recall(self, question: str, limit: int = 2, agent_id: str | None = None) -> list[str]:
        """Dated keyword recall over the journal, newest matches first."""
        q = question.strip()
        if not q:
            return []

        tokens = [t for t in _WORDS.findall(q.lower()) if t not in _STOPWORDS]
        if not tokens:
            return []

        query = " OR ".join(f'"{t}"' for t in tokens)
        sql = """
            SELECT j.entry, j.created_at FROM journal_fts
            JOIN journal j ON j.id = journal_fts.rowid
            WHERE journal_fts MATCH ?
        """
        params: list[object] = [query]
        if agent_id:
            sql += " AND j.agent_id = ?"
            params.append(agent_id)
        sql += " ORDER BY j.id DESC LIMIT ?"
        params.append(limit * 8)
        try:
            rows = self.conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            rows = []

        kept: list[str] = []
        for row in rows:
            entry = row["entry"]
            if len(entry) > 300:
                entry = entry[:300] + "…"
            kept.append(f"[{_date_prefix(row['created_at'])}] {entry}")
            if len(kept) == limit:
                break
        return kept

    # -- semantic recall -------------------------------------------------------

    def embedding_put(self, journal_id: int, model: str, vector: list[float]) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO journal_embeddings (journal_id, model, vector) "
            "VALUES (?, ?, ?)",
            (journal_id, model, json.dumps(vector)),
        )
        self.conn.commit()

    def journal_unembedded(self, model: str, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT j.id, j.entry FROM journal j
            LEFT JOIN journal_embeddings e
              ON e.journal_id = j.id AND e.model = ?
            WHERE e.journal_id IS NULL
            ORDER BY j.id LIMIT ?
            """,
            (model, limit),
        ).fetchall()
        return [{"id": r["id"], "entry": r["entry"]} for r in rows]

    def embedding_search(
        self,
        vector: list[float],
        model: str,
        k: int = 3,
        min_score: float = 0.25,
        agent_id: str | None = None,
    ) -> list[str]:
        """Dated cosine search over indexed journal entries."""
        sql = (
            "SELECT j.entry, j.created_at, e.vector FROM journal_embeddings e "
            "JOIN journal j ON j.id = e.journal_id WHERE e.model = ?"
        )
        params: list[object] = [model]
        if agent_id:
            sql += " AND j.agent_id = ?"
            params.append(agent_id)
        rows = self.conn.execute(sql, params).fetchall()
        query_norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        scored: list[tuple[float, str]] = []
        for row in rows:
            other = json.loads(row["vector"])
            denom = query_norm * (math.sqrt(sum(x * x for x in other)) or 1.0)
            score = sum(a * b for a, b in zip(vector, other)) / denom
            if score >= min_score:
                entry = row["entry"]
                if len(entry) > 300:
                    entry = entry[:300] + "…"
                scored.append((score, f"[{_date_prefix(row['created_at'])}] {entry}"))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [entry for _, entry in scored[:k]]

    # -- conversation history -------------------------------------------------

    def message_add(self, session_id: str, agent: str, role: str, content: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO messages (session_id, agent, role, content) VALUES (?, ?, ?, ?)",
            (session_id, agent, role, content),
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
        """Full stored transcript for one session, oldest first."""
        rows = self.conn.execute(
            """
            SELECT id, agent, role, content, created_at FROM messages
            WHERE session_id = ? ORDER BY id ASC LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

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
        prev = self._last_hash()
        ts = self.conn.execute("SELECT datetime('now') AS t").fetchone()["t"]
        digest = hashlib.sha256(f"{prev}{ts}{actor}{action}{subject}".encode()).hexdigest()
        self.conn.execute(
            "INSERT INTO audit (ts, actor, action, subject, prev_hash, hash) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, actor, action, subject, prev, digest),
        )
        self.conn.commit()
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
