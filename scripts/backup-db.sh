#!/usr/bin/env bash
# Take one consistent SQLite snapshot of XeRa memory and prune old snapshots.
#
#   scripts/backup-db.sh
#   XERA_DB=/path/hera.db XERA_BACKUP_DIR=/path/backups XERA_BACKUP_KEEP=14 \
#     scripts/backup-db.sh
#
# The snapshot uses SQLite's online backup API, so committed WAL data is
# included and the live service does not need to stop. Every snapshot is
# integrity-checked before it is kept; a corrupt copy is deleted and the run
# fails loudly. Safe to run from a systemd timer or cron.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${XERA_PYTHON:-$ROOT/server/.venv/bin/python}"
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3)"
KEEP="${XERA_BACKUP_KEEP:-14}"

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || die "XERA_BACKUP_KEEP must be a positive integer"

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
[[ -f "$DB" ]] || die "database not found: $DB"

BACKUP_DIR="${XERA_BACKUP_DIR:-$(dirname "$DB")/backups}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR" 2>/dev/null || true

if command -v flock >/dev/null 2>&1; then
  exec 9>"$BACKUP_DIR/.backup.lock"
  flock -n 9 || { say "another backup is running; nothing to do"; exit 0; }
fi

stamp="$(date -u +%Y%m%dT%H%M%S.%3NZ)"
out="$BACKUP_DIR/hera-$stamp.db"

PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" - "$DB" "$out" <<'PY'
import sys
from pathlib import Path

from hera.db_maintenance import backup_database

backup_database(Path(sys.argv[1]), Path(sys.argv[2]))
PY

if ! PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" - "$out" <<'PY'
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
then
  rm -f -- "$out"
  die "snapshot failed integrity check"
fi

# Keep the newest snapshots, delete the rest. Names are timestamp-sortable.
mapfile -t snapshots < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'hera-*.db' -printf '%T@ %p\n' \
  | sort -rn | cut -d' ' -f2-)
for old in "${snapshots[@]:$KEEP}"; do
  rm -f -- "$old"
done

kept=$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'hera-*.db' | wc -l | tr -d ' ')
say "backup ok: $out"
say "retained $kept snapshot(s) in $BACKUP_DIR (keep=$KEEP)"
