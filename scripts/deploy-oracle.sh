#!/usr/bin/env bash
# Deploy XeRa to the always-on Oracle VM (ssh alias: jarvis).
#
#   scripts/deploy-oracle.sh
#
# The VM runs the Python service + built web client under systemd and exposes
# them through Tailscale Serve. Secrets are copied from the owner's protected
# ~/.config/xera files and never printed or committed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE="${XERA_REMOTE:-jarvis}"
DEST="${XERA_DEST:-/home/ubuntu/xera}"
PUBLIC="${XERA_PUBLIC_URL:-https://instance-20261110-1326.tail90e587.ts.net}"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "building web client"
(cd "$ROOT/app" && npm run build)

say "checking VM"
ssh "$REMOTE" 'test -d /home/ubuntu && mkdir -p /home/ubuntu/xera/server/data /home/ubuntu/.config/xera'

say "copying service, UI, voices and models"
rsync -az --delete \
  --exclude '.venv' --exclude 'data' --exclude 'tests' --exclude '__pycache__' \
  "$ROOT/server/" "$REMOTE:$DEST/server/"
rsync -az --delete "$ROOT/config" "$ROOT/persona" "$REMOTE:$DEST/"
rsync -az --delete "$ROOT/app/dist" "$REMOTE:$DEST/app/"
rsync -az --delete "$ROOT/server/data/voices" "$REMOTE:$DEST/server/data/"
if [[ -d "$ROOT/server/data/avatar" ]]; then
  rsync -az --delete "$ROOT/server/data/avatar" "$REMOTE:$DEST/server/data/"
fi
if [[ -d "$ROOT/server/data/models" ]]; then
  rsync -az --delete "$ROOT/server/data/models" "$REMOTE:$DEST/server/data/"
fi

say "copying protected configuration"
if [[ -f "$HOME/.config/xera/xera.env" ]]; then
  scp -q "$HOME/.config/xera/xera.env" "$REMOTE:$DEST/server/.env"
fi
if [[ -f "$HOME/.config/xera/gemini.key" ]]; then
  scp -q "$HOME/.config/xera/gemini.key" "$REMOTE:/home/ubuntu/.config/xera/gemini.key"
fi

say "preparing one-time memory seed (existing VM memory is never overwritten)"
TMP_DIR="${TMPDIR:-/tmp/opencode}"
mkdir -p "$TMP_DIR"
BACKUP="$(mktemp "$TMP_DIR/xera-db-XXXXXX.db")"
trap 'rm -f "$BACKUP"' EXIT
PYTHONPATH="$ROOT/server${PYTHONPATH:+:$PYTHONPATH}" python3 - "$ROOT/server/data/hera.db" "$BACKUP" <<'PY'
import sys
from pathlib import Path
from hera.db_maintenance import backup_database

backup_database(Path(sys.argv[1]), Path(sys.argv[2]))
PY
scp -q "$BACKUP" "$REMOTE:$DEST/server/data/hera.db.seed"
rm -f "$BACKUP"
trap - EXIT

say "installing service and starting it"
ssh "$REMOTE" 'bash -s' <<'REMOTE_SCRIPT'
set -euo pipefail
cd /home/ubuntu/xera/server
python3 -m hera.db_maintenance prepare data/hera.db.seed data/hera.db --backup-dir data/backups --keep 10
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q fastapi uvicorn pydantic pydantic-settings httpx pyyaml faster-whisper piper-tts fastembed

python3 - <<'PY'
from pathlib import Path
p = Path('/home/ubuntu/xera/server/.env')
s = p.read_text()
root = '/home/ubuntu/xera/server'
s = s.replace('/home/mutaal/Documents/Default Project/XeRa-2.0/server/data/voices/en_US-lessac-medium.onnx', f'{root}/data/voices/en_US-lessac-medium.onnx')
s = s.replace('/home/mutaal/Documents/Default Project/XeRa-2.0/server/data/voices/en_US-ryan-medium.onnx', f'{root}/data/voices/en_US-ryan-medium.onnx')
s = s.replace('HERA_HOST=0.0.0.0', 'HERA_HOST=127.0.0.1')
p.write_text(s)
PY
chmod 600 .env /home/ubuntu/.config/xera/gemini.key 2>/dev/null || true
chmod 600 data/hera.db

cat > /tmp/xera-api.service <<'UNIT'
[Unit]
Description=XeRa companion API
After=network-online.target
Wants=network-online.target

[Service]
User=ubuntu
Group=ubuntu
WorkingDirectory=/home/ubuntu/xera/server
ExecStart=/home/ubuntu/xera/server/.venv/bin/python -m uvicorn hera.main:app --host 127.0.0.1 --port 8787
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
sudo mv /tmp/xera-api.service /etc/systemd/system/xera-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now xera-api
sudo systemctl restart xera-api
sudo tailscale serve --bg 8787 >/dev/null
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
  exit 1
fi
REMOTE_SCRIPT

say "healthy at $PUBLIC"
curl -fsS "$PUBLIC/health" >/dev/null
echo "XeRa is always-on."
