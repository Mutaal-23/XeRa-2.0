#!/usr/bin/env bash
# Self-test for the operational scripts owned by the repo (no network, no ssh).
#
#   scripts/ops-selftest.sh
#
# Covers: shell syntax, documentation checks, SQLite backup/retention/restore,
# installer state migration and .env path rewriting, and the deploy/package
# invariants that caused past incidents.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/server/.venv/bin/python"
[[ -x "$PY" ]] || PY="$(command -v python3)"
TMP_BASE="${TMPDIR:-/tmp/opencode}"
mkdir -p "$TMP_BASE"
TMP="$(mktemp -d "$TMP_BASE/xera-ops-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

pass() { printf 'PASS %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }

make_db() {
  "$PY" - "$1" "$2" <<'PY'
import sqlite3
import sys

conn = sqlite3.connect(sys.argv[1])
conn.execute("CREATE TABLE IF NOT EXISTS state (value TEXT)")
conn.execute("DELETE FROM state")
conn.execute("INSERT INTO state VALUES (?)", (sys.argv[2],))
conn.commit()
conn.close()
PY
}

read_db() {
  "$PY" - "$1" <<'PY'
import sqlite3
import sys

conn = sqlite3.connect(sys.argv[1])
try:
    print(conn.execute("SELECT value FROM state").fetchone()[0])
finally:
    conn.close()
PY
}

# 1. shell syntax
for script in "$ROOT"/scripts/*.sh; do
  bash -n "$script" || fail "bash -n $script"
done
pass "shell syntax"

# 2. documentation invariants
"$ROOT/scripts/check-docs.sh" >/dev/null || fail "check-docs.sh"
pass "documentation checks"

# 3. backup, integrity, retention and restore round-trip
db="$TMP/data/hera.db"
mkdir -p "$(dirname "$db")"
make_db "$db" "first"
export XERA_DB="$db" XERA_BACKUP_DIR="$TMP/backups" XERA_BACKUP_KEEP=2
"$ROOT/scripts/backup-db.sh" >/dev/null
sleep 0.05
make_db "$db" "second"
"$ROOT/scripts/backup-db.sh" >/dev/null
sleep 0.05
make_db "$db" "third"
"$ROOT/scripts/backup-db.sh" >/dev/null
snapshots=$(find "$TMP/backups" -maxdepth 1 -name 'hera-*.db' | wc -l | tr -d ' ')
[[ "$snapshots" == "2" ]] || fail "retention kept $snapshots snapshots, expected 2"

first="$(find "$TMP/backups" -maxdepth 1 -name 'hera-*.db' | sort | head -n1)"
make_db "$db" "changed-after-backup"
"$ROOT/scripts/restore-db.sh" "$first" --force >/dev/null
restored="$(read_db "$db")"
[[ "$restored" != "changed-after-backup" ]] || fail "restore did not replace the live database"
"$ROOT/scripts/restore-db.sh" "$first" --force >/dev/null
pass "backup retention and restore ($restored)"

# 4. installer migrates old state and rewrites voice paths
home="$TMP/home"
pkg="$TMP/package"
prefix="$TMP/prefix"
mkdir -p "$home/.config/xera" "$pkg/app/server" "$pkg/app/data/voices" \
  "$pkg/app/data/avatar" "$prefix/bin" "$prefix/share/xera/server/data/images"
: > "$pkg/xera"
chmod 755 "$pkg/xera"
cp "$ROOT/scripts/install.sh" "$pkg/install.sh"
: > "$pkg/app/data/voices/en_US-test.onnx"
: > "$pkg/app/data/avatar/hera-reference.png"
# Simulate an older install whose state still lives inside the package tree.
make_db "$prefix/share/xera/server/data/hera.db" "legacy"
: > "$prefix/share/xera/server/data/images/selfie.png"
cat > "$home/.config/xera/xera.env" <<'ENV'
HERA_TTS_VOICE=/old/place/en_US-test.onnx
HERA_XENO_TTS_VOICE=/old/place/missing.onnx
HERA_GEMINI_KEY_FILE=/old/place/gemini.key
ENV

HOME="$home" XDG_DATA_HOME="$TMP/data" PREFIX="$prefix" XERA_INSTALL_PORT=9 \
  bash "$pkg/install.sh" >/dev/null

env_file="$prefix/share/xera/server/.env"
grep -qx "HERA_TTS_VOICE=$prefix/share/xera/data/voices/en_US-test.onnx" "$env_file" \
  || fail "installer did not rewrite HERA_TTS_VOICE"
grep -qx 'HERA_GEMINI_KEY_FILE=~/.config/xera/gemini.key' "$env_file" \
  || fail "installer did not rewrite HERA_GEMINI_KEY_FILE"
state="$TMP/data/xera-state"
[[ "$(read_db "$state/hera.db")" == "legacy" ]] || fail "installer did not migrate the database"
[[ -f "$state/images/selfie.png" ]] || fail "installer did not migrate generated images"
[[ "$(stat -c '%a' "$state")" == "700" ]] || fail "installer left state directory readable by others"
[[ "$(stat -c '%a' "$state/hera.db")" == "600" ]] || fail "installer left database readable by others"
pass "installer state migration, permissions and .env rewrite"

timeout 10 "$PY" -m http.server 18787 --bind 127.0.0.1 >/dev/null 2>&1 &
live_pid=$!
ready=0
for _ in $(seq 1 50); do
  if "$PY" -c 'import socket; socket.create_connection(("127.0.0.1",18787),timeout=0.1).close()' >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 0.05
done
[[ "$ready" == "1" ]] || fail "fake backend did not start for installer refusal test"
if HOME="$home" XDG_DATA_HOME="$TMP/data" PREFIX="$prefix" XERA_INSTALL_PORT=18787 \
  bash "$pkg/install.sh" >/dev/null 2>&1; then
  fail "installer replaced state while a backend was answering"
fi
kill "$live_pid" 2>/dev/null || true
wait "$live_pid" 2>/dev/null || true
pass "installer refuses a live backend"

# 5. deploy invariants: configurable destination, no secret/state copy
grep -q 'XERA_DEST' "$ROOT/scripts/deploy-oracle.sh" || fail "deploy ignores XERA_DEST"
grep -q -- "--exclude '.env'" "$ROOT/scripts/deploy-oracle.sh" || fail "deploy may copy .env"
grep -q -- "--exclude 'data/'" "$ROOT/scripts/deploy-oracle.sh" || fail "deploy may copy state"
grep -q 'app/dist/' "$ROOT/scripts/deploy-oracle.sh" || fail "deploy does not preserve the server UI dist path"
grep -q 'HERA_API_TOKEN is absent' "$ROOT/scripts/deploy-oracle.sh" \
  || fail "deploy does not warn when application authentication is disabled"
grep -q 'line.startswith("HERA_UPSTREAM_URL=")' "$ROOT/scripts/deploy-oracle.sh" \
  || fail "deploy may copy desktop upstream configuration onto the VM"
pass "deploy destination, UI layout, auth/upstream safety and exclusions"

# 6. package builds the sidecar before Tauri and ships no state
sidecar_line=$(grep -n 'assembling the app tree' "$ROOT/scripts/package.sh" | cut -d: -f1)
tauri_line=$(grep -n 'npx tauri build' "$ROOT/scripts/package.sh" | cut -d: -f1)
[[ -n "$sidecar_line" && -n "$tauri_line" && "$sidecar_line" -lt "$tauri_line" ]] \
  || fail "package builds Tauri before the sidecar exists"
grep -q -- "--exclude '.env'" "$ROOT/scripts/package.sh" || fail "package may ship .env"
grep -q 'server/.venv/bin/pip install' "$ROOT/scripts/package.sh" \
  || fail "package does not install through the server venv it creates"
pass "package build order, clean-checkout install and exclusions"

# 7. dependency declarations and pins agree
grep -q '^voice = \[' "$ROOT/server/pyproject.toml" || fail "pyproject lacks the voice extra"
for dep in piper-tts fastembed numpy faster-whisper; do
  grep -q "^$dep==" "$ROOT/server/constraints.txt" || fail "constraints.txt lacks $dep"
done
pass "dependency extras and constraints"

# 8. CI workflow covers the required jobs
ci="$ROOT/.github/workflows/ci.yml"
[[ -f "$ci" ]] || fail "missing CI workflow"
for job in backend web flutter cargo secrets docs; do
  grep -q "^  $job:" "$ci" || fail "CI job missing: $job"
done
grep -q 'run: npm test' "$ci" || fail "CI does not run web speech/lease tests"
pass "CI workflow jobs and web tests"

echo
echo "ops self-test passed"
