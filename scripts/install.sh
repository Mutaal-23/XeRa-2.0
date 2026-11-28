#!/usr/bin/env bash
# Install XeRa for the current user. No root, no system packages.
#
#   ./install.sh                 # into ~/.local
#   PREFIX=/opt/xera ./install.sh
#
# Everything lives under one folder ($PREFIX/share/xera): the app, the Python
# service, its virtualenv and the voice model. Removing that folder removes
# XeRa.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
APP="$PREFIX/share/xera"
BIN="$PREFIX/bin"
DESKTOP_DIR="$PREFIX/share/applications"

if [[ ! -x "$HERE/xera" || ! -d "$HERE/app/server" ]]; then
  echo "install.sh must sit next to the xera binary and the app/ folder" >&2
  exit 1
fi

mkdir -p "$PREFIX/share" "$BIN" "$DESKTOP_DIR"

# Preserve runtime state before replacing an older install. Newer desktop builds
# keep this outside the package tree at $XDG_DATA_HOME/xera-state.
STATE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/xera-state"
if [[ -f "$APP/server/data/hera.db" && ! -f "$STATE_DIR/hera.db" ]]; then
  mkdir -p "$STATE_DIR"
  for suffix in "" "-wal" "-shm"; do
    if [[ -f "$APP/server/data/hera.db$suffix" ]]; then
      cp -a "$APP/server/data/hera.db$suffix" "$STATE_DIR/hera.db$suffix"
    fi
  done
fi

echo "installing to $APP"
rm -rf "$APP"
cp -a "$HERE/app" "$APP"
if [[ -f "$HOME/.config/xera/xera.env" ]]; then
  cp "$HOME/.config/xera/xera.env" "$APP/server/.env"
  chmod 600 "$APP/server/.env"
fi
install -m 755 "$HERE/xera" "$BIN/xera"
chmod 600 "$APP/server/.env" 2>/dev/null || true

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
