#!/usr/bin/env bash
# Restore XeRa memory from a snapshot taken by scripts/backup-db.sh.
#
#   scripts/restore-db.sh ~/.local/share/xera-state/backups/hera-20260101T033000.000Z.db
#   scripts/restore-db.sh <backup> --force       # service still running
#
# The current database is snapshotted first, so a mistaken restore is
# reversible. Stop the service before restoring; --force skips the check.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${XERA_PYTHON:-$ROOT/server/.venv/bin/python}"
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3)"
PORT="${HERA_PORT:-8787}"

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

backup="${1:-}"
force=0
for arg in "${@:2}"; do
  case "$arg" in
    --force) force=1 ;;
    *) die "unknown option: $arg" ;;
  esac
done
[[ -n "$backup" ]] || die "usage: scripts/restore-db.sh <backup.db> [--force]"
[[ -f "$backup" ]] || die "backup not found: $backup"

default_db() {
  if [[ -n "${HERA_DATA_DIR:-}" && -f "$HERA_DATA_DIR/hera.db" ]]; then
    printf '%s' "$HERA_DATA_DIR/hera.db"
    return 0
  fi
  local state="${XDG_DATA_HOME:-$HOME/.local/share}/xera-state/hera.db"
  if [[ -f "$state" ]]; then
    printf '%s' "$state"
    return 0
  fi
  if [[ -f "$ROOT/server/data/hera.db" ]]; then
    printf '%s' "$ROOT/server/data/hera.db"
    return 0
  fi
  if [[ -f "$ROOT/data/hera.db" ]]; then
    printf '%s' "$ROOT/data/hera.db"
    return 0
  fi
  return 1
}

DB="${XERA_DB:-}"
if [[ -z "$DB" ]]; then
  DB="$(default_db)" || die "no XeRa database found; set XERA_DB"
fi
BACKUP_DIR="${XERA_BACKUP_DIR:-$(dirname "$DB")/backups}"
mkdir -p "$BACKUP_DIR"

check_integrity() {
  PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" - "$1" <<'PY'
import sqlite3
import sys

conn = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
try:
    row = conn.execute("PRAGMA integrity_check").fetchone()
finally:
    conn.close()
if not row or row[0] != "ok":
    raise SystemExit(f"integrity check failed: {row!r}")
PY
}

check_integrity "$backup"

if ((!force)); then
  if curl -fsS --max-time 2 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    die "service is answering on :$PORT; stop it first (or pass --force)"
  fi
  if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet xera-api 2>/dev/null; then
    die "xera-api is active; stop it first (or pass --force)"
  fi
fi

if [[ -f "$DB" ]]; then
  stamp="$(date -u +%Y%m%dT%H%M%S.%3NZ)"
  pre="$BACKUP_DIR/pre-restore-$stamp.db"
  PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" - "$DB" "$pre" <<'PY'
import sys
from pathlib import Path

from hera.db_maintenance import backup_database

backup_database(Path(sys.argv[1]), Path(sys.argv[2]))
PY
  say "current database saved to $pre"
fi

rm -f -- "$DB-wal" "$DB-shm"
tmp="$DB.restore.$$"
trap 'rm -f -- "$tmp"' EXIT
cp -- "$backup" "$tmp"
chmod 600 "$tmp"
mv -f -- "$tmp" "$DB"
trap - EXIT

check_integrity "$DB"
say "restored $DB from $backup"
say "start the service, then confirm GET /health and GET /api/v1/memory/journal"
