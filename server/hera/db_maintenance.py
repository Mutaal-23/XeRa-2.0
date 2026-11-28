"""Safe SQLite snapshots and first-run seeding for deployments."""

from __future__ import annotations

import argparse
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path


def backup_database(source: Path, destination: Path) -> None:
    """Copy a consistent SQLite snapshot, including any committed WAL data."""
    source = source.resolve()
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    destination.chmod(0o600)


def prepare_database(
    seed: Path,
    target: Path,
    *,
    backup_dir: Path,
    keep: int = 10,
) -> str:
    """Preserve an existing VM database, or atomically install the first seed.

    Returns ``preserved`` or ``seeded``. A stale WAL without its main database
    is ambiguous, so seeding refuses to proceed rather than risking live state.
    """
    seed = seed.resolve()
    target = target.resolve()
    backup_dir = backup_dir.resolve()
    if not seed.is_file():
        raise FileNotFoundError(seed)

    if target.exists():
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        backup_database(target, backup_dir / f"hera-{stamp}.db")
        backups = sorted(
            backup_dir.glob("hera-*.db"), key=lambda path: path.stat().st_mtime, reverse=True
        )
        for old in backups[max(keep, 1) :]:
            old.unlink()
        seed.unlink()
        return "preserved"

    if Path(f"{target}-wal").exists() or Path(f"{target}-shm").exists():
        raise RuntimeError(f"refusing to seed over orphaned SQLite sidecars: {target}")

    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(seed, target)
    target.chmod(0o600)
    return "seeded"


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    snapshot = sub.add_parser("snapshot")
    snapshot.add_argument("source", type=Path)
    snapshot.add_argument("destination", type=Path)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("seed", type=Path)
    prepare.add_argument("target", type=Path)
    prepare.add_argument("--backup-dir", type=Path, required=True)
    prepare.add_argument("--keep", type=int, default=10)
    args = parser.parse_args()
    if args.command == "snapshot":
        backup_database(args.source, args.destination)
    else:
        print(prepare_database(
            args.seed,
            args.target,
            backup_dir=args.backup_dir,
            keep=args.keep,
        ))


if __name__ == "__main__":
    main()
