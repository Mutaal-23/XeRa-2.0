import sqlite3
from pathlib import Path

import pytest

from hera.db_maintenance import backup_database, prepare_database


def _database(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE state (value TEXT)")
    conn.execute("INSERT INTO state VALUES (?)", (value,))
    conn.commit()
    conn.close()


def _value(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT value FROM state").fetchone()[0]
    finally:
        conn.close()


def test_snapshot_is_consistent(tmp_path) -> None:
    source = tmp_path / "source.db"
    snapshot = tmp_path / "snapshot.db"
    _database(source, "live")
    backup_database(source, snapshot)
    assert _value(snapshot) == "live"
    assert snapshot.stat().st_mode & 0o777 == 0o600


def test_prepare_preserves_vm_database_and_backs_it_up(tmp_path) -> None:
    seed = tmp_path / "seed.db"
    target = tmp_path / "data" / "hera.db"
    backups = tmp_path / "data" / "backups"
    _database(seed, "laptop")
    _database(target, "phone-only")

    result = prepare_database(seed, target, backup_dir=backups)

    assert result == "preserved"
    assert _value(target) == "phone-only"
    assert not seed.exists()
    assert _value(next(backups.glob("hera-*.db"))) == "phone-only"


def test_prepare_seeds_only_when_database_is_missing(tmp_path) -> None:
    seed = tmp_path / "seed.db"
    target = tmp_path / "data" / "hera.db"
    _database(seed, "initial")

    result = prepare_database(seed, target, backup_dir=tmp_path / "backups")

    assert result == "seeded"
    assert _value(target) == "initial"
    assert not seed.exists()


def test_prepare_refuses_orphaned_wal(tmp_path) -> None:
    seed = tmp_path / "seed.db"
    target = tmp_path / "hera.db"
    _database(seed, "initial")
    Path(f"{target}-wal").write_bytes(b"ambiguous")

    with pytest.raises(RuntimeError, match="orphaned SQLite sidecars"):
        prepare_database(seed, target, backup_dir=tmp_path / "backups")
    assert not target.exists()
