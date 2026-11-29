import sqlite3

from hera.memory import MemoryStore
from hera.reset import reset_runtime_memory


def test_reset_backs_up_and_clears_runtime_state(tmp_path) -> None:
    db = tmp_path / "hera.db"
    memory = MemoryStore(db)
    entity = memory.ensure_entity("user")
    memory.add_fact(entity, "city", "Lahore")
    memory.journal_add("user: hello\nhera: hi")
    memory.message_add("s1", "user", "user", "hello")
    memory.media_add(
        "a" * 32,
        agent="hera",
        prompt="portrait",
        alt="Hera",
        path=str(tmp_path / "images" / "a.png"),
        mime_type="image/png",
        bytes_count=3,
    )

    backup = reset_runtime_memory(db, tmp_path / "backups", delete_images=True)

    assert backup.is_file()
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='journal_fts'").fetchone()[0] == 1
    finally:
        conn.close()
    old = sqlite3.connect(backup)
    try:
        assert old.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1
        assert old.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 1
    finally:
        old.close()
