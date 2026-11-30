#!/usr/bin/env bash
# Deploy XeRa to the always-on Oracle VM (ssh alias: jarvis by default).
#
#   scripts/deploy-oracle.sh
#   XERA_REMOTE=jarvis XERA_DEST=/home/ubuntu/xera scripts/deploy-oracle.sh
#
# What it does, in order:
#   1. checks required and optional tools on the VM and reports what is missing;
#   2. copies code, config, persona and the built UI, never secrets or state;
#   3. copies protected configuration from ~/.config/xera and rewrites absolute
#      voice/key paths for the VM layout;
#   4. installs pinned dependencies from server/constraints.txt;
#   5. seeds memory only when the VM database is absent, keeps the VM backup on
#      every later deploy, and installs the backup timer;
#   6. restarts the service and waits for /health.
#
# Local state (server/data, *.db, images, backups, .env, *.key) is never sent.
# Optional voice/embedding extras that have no ARM wheel are reported and
# skipped instead of failing the deploy.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE="${XERA_REMOTE:-jarvis}"
DEST="${XERA_DEST:-}"
PUBLIC="${XERA_PUBLIC_URL:-https://instance-20261110-1326.tail90e587.ts.net}"
KEEP="${XERA_BACKUP_KEEP:-14}"
SYNC_VOICES="${XERA_SYNC_VOICES:-0}"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die() { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

for tool in ssh scp rsync npm python3 curl; do
  command -v "$tool" >/dev/null 2>&1 || die "local tool missing: $tool"
done

[[ -f "$ROOT/server/pyproject.toml" ]] || die "run this from the XeRa checkout"

if [[ -z "$DEST" ]]; then
  REMOTE_HOME="$(ssh "$REMOTE" 'printf %s "$HOME"')" || die "cannot reach $REMOTE over ssh"
  DEST="$REMOTE_HOME/xera"
fi

[[ "$DEST" = /* ]] || die "XERA_DEST must be an absolute path (got: $DEST)"
[[ "$DEST" != *[[:space:]]* ]] || die "XERA_DEST must not contain whitespace"

say "checking VM capabilities ($REMOTE)"
CAPS="$(ssh "$REMOTE" bash -s <<'CAPS'
set -u
for tool in python3 rsync systemctl curl tesseract grim pw-record parecord tailscale gst-inspect-1.0; do
  if command -v "$tool" >/dev/null 2>&1; then echo "$tool=ok"; else echo "$tool=missing"; fi
done
if python3 -c 'import venv, ensurepip' >/dev/null 2>&1; then echo "venv=ok"; else echo "venv=missing"; fi
CAPS
)"

missing_required=()
missing_optional=()
while IFS='=' read -r name state; do
  [[ -n "$name" ]] || continue
  if [[ "$state" == "ok" ]]; then
    continue
  fi
  case "$name" in
    python3|rsync|systemctl|curl|venv) missing_required+=("$name") ;;
    *) missing_optional+=("$name") ;;
  esac
done <<< "$CAPS"

if ((${#missing_required[@]})); then
  die "VM is missing required tools: ${missing_required[*]} (install them, then re-run)"
fi
if ((${#missing_optional[@]})); then
  warn "VM lacks optional tools: ${missing_optional[*]}"
  warn "screen OCR, camera capture, live mic or Tailscale Serve may be unavailable"
fi

say "building web client"
(cd "$ROOT/app" && npm run build)

say "copying service, UI, config and scripts (no secrets, no state)"
ssh "$REMOTE" "mkdir -p '$DEST/server/data' '$DEST/app/dist' '$DEST/config' '$DEST/persona' '$DEST/scripts' '$DEST/systemd' '$DEST/docs'"

# --delete is safe here because excluded paths are protected by rsync itself.
rsync -az --delete \
  --exclude '.venv/' --exclude '__pycache__/' --exclude '*.pyc' \
  --exclude '.pytest_cache/' --exclude '.ruff_cache/' --exclude '*.egg-info/' \
  --exclude 'tests/' --exclude 'data/' --exclude '.env' --exclude '*.key' \
  --exclude '*.db' --exclude '*.db-*' --exclude 'backups/' --exclude 'images/' \
  --exclude 'reset-backups/' \
  "$ROOT/server/" "$REMOTE:$DEST/server/"

rsync -az --delete "$ROOT/config/" "$REMOTE:$DEST/config/"
rsync -az --delete "$ROOT/persona/" "$REMOTE:$DEST/persona/"
rsync -az --delete "$ROOT/app/dist/" "$REMOTE:$DEST/app/dist/"
rsync -az --delete "$ROOT/docs/" "$REMOTE:$DEST/docs/"
rsync -az "$ROOT/config/systemd/" "$REMOTE:$DEST/systemd/"
rsync -az "$ROOT/scripts/backup-db.sh" "$ROOT/scripts/restore-db.sh" "$REMOTE:$DEST/scripts/"

say "copying voices and the avatar reference only when absent"
if [[ -d "$ROOT/server/data/voices" ]]; then
  voice_flag=(--ignore-existing)
  if [[ "$SYNC_VOICES" == "1" ]]; then
    voice_flag=()
  fi
  rsync -az "${voice_flag[@]}" "$ROOT/server/data/voices/" "$REMOTE:$DEST/server/data/voices/"
else
  warn "no local voices; the VM keeps whatever it already has"
fi
if [[ -d "$ROOT/server/data/avatar" ]]; then
  rsync -az --ignore-existing "$ROOT/server/data/avatar/" "$REMOTE:$DEST/server/data/avatar/"
fi

say "copying protected configuration"
if [[ -f "$HOME/.config/xera/xera.env" ]]; then
  scp -q "$HOME/.config/xera/xera.env" "$REMOTE:$DEST/server/.env"
  ssh "$REMOTE" "chmod 600 '$DEST/server/.env'"
else
  warn "$HOME/.config/xera/xera.env is missing; leaving the VM .env untouched"
fi
if [[ -f "$HOME/.config/xera/gemini.key" ]]; then
  ssh "$REMOTE" 'mkdir -p "$HOME/.config/xera"'
  scp -q "$HOME/.config/xera/gemini.key" "$REMOTE:.config/xera/gemini.key"
  ssh "$REMOTE" 'chmod 600 "$HOME/.config/xera/gemini.key"'
fi

say "seeding memory only when the VM database is absent"
SEED_DB=""
if [[ -f "$ROOT/server/data/hera.db" ]]; then
  SEED_DB="$ROOT/server/data/hera.db"
elif [[ -f "${XDG_DATA_HOME:-$HOME/.local/share}/xera-state/hera.db" ]]; then
  SEED_DB="${XDG_DATA_HOME:-$HOME/.local/share}/xera-state/hera.db"
fi
if [[ -n "$SEED_DB" ]]; then
  TMP_DIR="${TMPDIR:-/tmp/opencode}"
  mkdir -p "$TMP_DIR"
  BACKUP="$(mktemp "$TMP_DIR/xera-db-XXXXXX.db")"
  trap 'rm -f "$BACKUP"' EXIT
  PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" python3 - "$SEED_DB" "$BACKUP" <<'PY'
import sys
from pathlib import Path
from hera.db_maintenance import backup_database

backup_database(Path(sys.argv[1]), Path(sys.argv[2]))
PY
  scp -q "$BACKUP" "$REMOTE:$DEST/server/data/hera.db.seed"
  rm -f "$BACKUP"
  trap - EXIT
else
  warn "no local database to seed from; the VM keeps its own memory"
fi

say "installing dependencies and starting the service"
ssh "$REMOTE" env XERA_DEST="$DEST" XERA_BACKUP_KEEP="$KEEP" bash -s <<'REMOTE_SCRIPT'
set -euo pipefail
dest="${XERA_DEST:?XERA_DEST is required}"
keep="${XERA_BACKUP_KEEP:-14}"
cd "$dest/server"

if [[ -f data/hera.db.seed ]]; then
  PYTHONPATH="$dest/server" python3 -m hera.db_maintenance prepare \
    data/hera.db.seed data/hera.db --backup-dir data/backups --keep 10
fi

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi

pip_args=(-e "$dest/server")
if [[ -f "$dest/server/constraints.txt" ]]; then
  pip_args+=(-c "$dest/server/constraints.txt")
fi
.venv/bin/pip install -q --disable-pip-version-check "${pip_args[@]}"

voice_args=(-e "$dest/server[voice]")
if [[ -f "$dest/server/constraints.txt" ]]; then
  voice_args+=(-c "$dest/server/constraints.txt")
fi
if .venv/bin/pip install -q --disable-pip-version-check "${voice_args[@]}"; then
  echo "voice extras: installed"
else
  echo "voice extras: unsupported on this host (audible TTS and semantic recall stay off)" >&2
fi

.venv/bin/python - <<'PY'
import importlib.util
for module in ("fastapi", "uvicorn", "piper", "fastembed", "faster_whisper", "numpy"):
    print(f"capability {module}={'ok' if importlib.util.find_spec(module) else 'missing'}")
PY

DEST="$dest" python3 - <<'PY'
import os
import re
from pathlib import Path

dest = Path(os.environ["DEST"])
env = dest / "server" / ".env"
if not env.exists():
    raise SystemExit(0)
voices = dest / "server" / "data" / "voices"
by_name = {p.name: p for p in voices.glob("*.onnx")} if voices.is_dir() else {}
lines = []
for line in env.read_text(encoding="utf-8").splitlines():
    match = re.match(r"^(HERA_(?:XENO_)?TTS_VOICE|HERA_GEMINI_KEY_FILE)=(.*)$", line)
    if match:
        key, value = match.group(1), match.group(2).strip()
        name = Path(value).expanduser().name
        if key == "HERA_GEMINI_KEY_FILE":
            if name:
                line = f"{key}=~/.config/xera/{name}"
        elif name in by_name:
            line = f"{key}={by_name[name]}"
    elif line.startswith("HERA_HOST="):
        line = "HERA_HOST=127.0.0.1"
    elif line.startswith("HERA_DATA_DIR="):
        # The VM keeps state inside the deployed tree; an inherited desktop
        # path would point at a directory that does not exist here.
        continue
    elif line.startswith("HERA_UPSTREAM_URL="):
        # Desktop-only proxy configuration must never make the VM proxy itself.
        continue
    lines.append(line)
env.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
PY

chmod 600 .env
if ! grep -q '^HERA_API_TOKEN=..' .env; then
  echo "warning: HERA_API_TOKEN is absent; application API authentication is disabled" >&2
fi
if [[ -f data/hera.db ]]; then
  chmod 600 data/hera.db
fi
if [[ -f "$HOME/.config/xera/gemini.key" ]]; then
  chmod 600 "$HOME/.config/xera/gemini.key"
fi

cat > /tmp/xera-api.service <<UNIT
[Unit]
Description=XeRa companion API
After=network-online.target
Wants=network-online.target

[Service]
User=$(id -un)
Group=$(id -gn)
WorkingDirectory=$dest/server
ExecStart=$dest/server/.venv/bin/python -m uvicorn hera.main:app --host 127.0.0.1 --port 8787
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
sudo install -m 644 /tmp/xera-api.service /etc/systemd/system/xera-api.service

if [[ -f "$dest/systemd/xera-backup.service" && -f "$dest/systemd/xera-backup.timer" ]]; then
  for unit in xera-backup.service xera-backup.timer; do
    sed -e "s|@XERA_HOME@|$dest|g" -e "s|@XERA_USER@|$(id -un)|g" \
      -e "s|XERA_BACKUP_KEEP=14|XERA_BACKUP_KEEP=$keep|g" \
      "$dest/systemd/$unit" > "/tmp/$unit"
    sudo install -m 644 "/tmp/$unit" "/etc/systemd/system/$unit"
  done
else
  echo "backup units missing from the deploy; skipping the timer" >&2
fi

sudo systemctl daemon-reload
sudo systemctl enable --now xera-api
sudo systemctl restart xera-api
if command -v tailscale >/dev/null 2>&1; then
  sudo tailscale serve --bg 8787 >/dev/null
else
  echo "tailscale is absent; service stays on 127.0.0.1 only" >&2
fi
if [[ -f /etc/systemd/system/xera-backup.timer ]]; then
  sudo systemctl enable --now xera-backup.timer
fi

ready=0
for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8787/health >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" != "1" ]]; then
  echo "XeRa did not become healthy within 30 seconds" >&2
  sudo systemctl status --no-pager xera-api >&2 || true
  exit 1
fi
REMOTE_SCRIPT

say "verifying public endpoint"
if command -v curl >/dev/null 2>&1 && curl -fsS --max-time 15 "$PUBLIC/health" >/dev/null 2>&1; then
  echo "healthy at $PUBLIC"
elif curl -fsS --max-time 5 http://127.0.0.1:8787/health >/dev/null 2>&1; then
  echo "local health is fine; $PUBLIC is not reachable from here (Tailscale off?)"
else
  die "service did not answer through $PUBLIC"
fi

echo
echo "XeRa is always-on at $DEST; memory is backed up daily by xera-backup.timer."
