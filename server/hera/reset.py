"""Reset runtime memory while preserving schema, persona and training files."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

_RUNTIME_TABLES = (
    "document_chunks_fts",
    "document_chunks",
    "documents",
    "relations",
    "journal_embeddings",
    "journal_fts",
    "journal",
    "messages",
    "facts",
    "aliases",
    "entities",
    "commitments",
    "approvals",
    "outbound",
    "audit",
    "media",
    "meta",
)


def reset_runtime_memory(
    db_path: str | Path,
    backup_dir: str | Path,
    *,
    delete_images: bool = False,
) -> Path:
    """Back up and clear runtime state; return the backup path."""
    source = Path(db_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    backups = Path(backup_dir).resolve()
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = backups / f"hera-before-reset-{stamp}-{uuid.uuid4().hex[:8]}.db"

    src = sqlite3.connect(source)
    dst = sqlite3.connect(backup)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    backup.chmod(0o600)

    conn = sqlite3.connect(source)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        existing = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
        }
        with conn:
            for table in _RUNTIME_TABLES:
                if table in existing:
                    conn.execute(f"DELETE FROM {table}")
            if "sqlite_sequence" in existing:
                conn.execute("DELETE FROM sqlite_sequence")
        conn.execute("VACUUM")
    finally:
        conn.close()

    if delete_images:
        images = source.parent / "images"
        if images.is_dir():
            for path in images.iterdir():
                if path.is_file():
                    path.unlink()
    return backup
