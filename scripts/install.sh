#!/usr/bin/env bash
# Install XeRa for the current user. No root, no system packages.
#
#   ./install.sh                 # into ~/.local
#   PREFIX=/opt/xera ./install.sh
#
# Everything lives under one folder ($PREFIX/share/xera): the app, the Python
# service, its virtualenv, the voices and the avatar reference. Runtime state
# (database, generated media) lives outside that folder in
# ${XDG_DATA_HOME:-~/.local/share}/xera-state, so reinstalling never deletes a
# conversation. Removing both folders removes XeRa.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
APP="$PREFIX/share/xera"
BIN="$PREFIX/bin"
DESKTOP_DIR="$PREFIX/share/applications"
STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/xera-state"
PORT="${XERA_INSTALL_PORT:-8787}"

if [[ ! -x "$HERE/xera" || ! -d "$HERE/app/server" ]]; then
  echo "install.sh must sit next to the xera binary and the app/ folder" >&2
  exit 1
fi

PYTHON_BIN="$HERE/app/server/.venv/bin/python"
[[ -x "$PYTHON_BIN" ]] || PYTHON_BIN="$(command -v python3)"
if "$PYTHON_BIN" - "$PORT" <<'PY'
import socket
import sys

try:
    with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=0.3):
        pass
except OSError:
    raise SystemExit(1)
raise SystemExit(0)
PY
then
  echo "XeRa is answering on port $PORT; stop it before installing" >&2
  exit 1
fi

mkdir -p "$PREFIX/share" "$BIN" "$DESKTOP_DIR" "$STATE_DIR"
chmod 700 "$STATE_DIR"

# Preserve runtime state before replacing an older install. Desktop builds keep
# the database and generated media outside the package tree at $STATE_DIR.
copy_missing() {
  local source="$1" target="$2"
  [[ -e "$source" ]] || return 0
  mkdir -p "$target"
  if [[ -d "$source" ]]; then
    cp -a -n "$source/." "$target/" 2>/dev/null || true
  else
    cp -a -n "$source" "$target/" 2>/dev/null || true
  fi
}

if [[ -f "$APP/server/data/hera.db" && ! -f "$STATE_DIR/hera.db" ]]; then
  for suffix in "" "-wal" "-shm"; do
    if [[ -f "$APP/server/data/hera.db$suffix" ]]; then
      cp -a "$APP/server/data/hera.db$suffix" "$STATE_DIR/hera.db$suffix"
    fi
  done
fi

# Migrate generated selfies and a legacy avatar folder into the external state
# directory. Packaged voices/reference stay in the app tree; both layouts are
# searched at runtime.
for legacy in "$APP/server/data" "$APP/data"; do
  copy_missing "$legacy/images" "$STATE_DIR/images"
  copy_missing "$legacy/avatar" "$STATE_DIR/avatar"
done
if [[ -f "$STATE_DIR/hera.db" ]]; then
  chmod 600 "$STATE_DIR/hera.db"
fi

echo "installing to $APP"
rm -rf "$APP"
cp -a "$HERE/app" "$APP"
install -m 755 "$HERE/xera" "$BIN/xera"

if [[ -f "$HOME/.config/xera/xera.env" ]]; then
  cp "$HOME/.config/xera/xera.env" "$APP/server/.env"
fi

# Rewrite owner-specific absolute paths for the installed layout. Only known
# keys are touched; secret values are never printed or copied anywhere else.
if [[ -f "$APP/server/.env" ]]; then
  PYTHON_BIN="$APP/server/.venv/bin/python"
  [[ -x "$PYTHON_BIN" ]] || PYTHON_BIN="$(command -v python3)"
  "$PYTHON_BIN" - "$APP" <<'PY'
import os
import re
import sys
from pathlib import Path

app = Path(sys.argv[1])
env = app / "server" / ".env"
voices = app / "data" / "voices"
by_name = {p.name: p for p in voices.glob("*.onnx")} if voices.is_dir() else {}
lines = []
for line in env.read_text(encoding="utf-8").splitlines():
    match = re.match(r"^(HERA_(?:XENO_)?TTS_VOICE|HERA_GEMINI_KEY_FILE)=(.*)$", line)
    if match:
        key, value = match.group(1), match.group(2).strip()
        name = Path(os.path.expanduser(value)).name if value else ""
        if key == "HERA_GEMINI_KEY_FILE" and name:
            line = f"{key}=~/.config/xera/{name}"
        elif name in by_name:
            line = f"{key}={by_name[name]}"
    lines.append(line)
env.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
PY
  chmod 600 "$APP/server/.env"
fi

if [[ -f "$HERE/icon.png" ]]; then
  cp "$HERE/icon.png" "$APP/icon.png"
fi

cat > "$DESKTOP_DIR/XeRa.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=XeRa
Comment=Hera, your companion
Exec=env XERA_HOME=$APP $BIN/xera
Icon=$APP/icon.png
Terminal=false
Categories=Utility;
StartupWMClass=xera
EOF
chmod 644 "$DESKTOP_DIR/XeRa.desktop"
update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true

echo
echo "done. Launch it from your app menu, or run:"
echo "  XERA_HOME=$APP $BIN/xera"
echo
echo "State:   $STATE_DIR"
echo "Backup:  XERA_DB=$STATE_DIR/hera.db XERA_BACKUP_DIR=$STATE_DIR/backups $APP/scripts/backup-db.sh"
echo "Restore: $APP/scripts/restore-db.sh <snapshot.db>"
