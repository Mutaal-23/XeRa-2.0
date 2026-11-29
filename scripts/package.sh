#!/usr/bin/env bash
# Build a distributable XeRa install.
#
# Produces one archive holding the desktop binary, the Python service with its
# virtualenv, the voice model, the config and an installer. Unpack it anywhere
# and run ./install.sh — no root, no system Python, no package manager.
#
#   scripts/package.sh          # build the UI first
#   scripts/package.sh --no-ui  # reuse the existing app/dist
#
# The archive contains no API keys. The installer reads the owner's protected
# ~/.config/xera/xera.env and the Gemini key stays in its own chmod-600 file.
# Keep the artifact private anyway (it contains your persona and project).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TREE="$ROOT/app/src-tauri/sidecar"
OUT="$ROOT/dist"
VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ROOT/app/src-tauri/tauri.conf.json")"
NAME="XeRa-$VERSION-x86_64"
SKIP_UI=0
[[ "${1:-}" == "--no-ui" ]] && SKIP_UI=1

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

if [[ $SKIP_UI -eq 0 ]]; then
  say "building UI"
  (cd "$ROOT/app" && npm run build)
fi

say "building the desktop binary"
(cd "$ROOT/app" && npx tauri build --no-bundle)

say "assembling the app tree"
rm -rf "$TREE"
mkdir -p "$TREE/data"

# Service + virtualenv (no tests, no caches, no local databases).
rsync -a \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' \
  --exclude 'tests' --exclude 'data' --exclude '*.db' --exclude '*.db-*' \
  --exclude '.env' \
  "$ROOT/server" "$TREE/"

find "$TREE/server/.venv" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$TREE/server/.venv" -name '*.pyc' -delete 2>/dev/null || true

rsync -a "$ROOT/config" "$TREE/"
rsync -a "$ROOT/persona" "$TREE/"

# The built UI is served by the service, not only loaded inside the window.
mkdir -p "$TREE/app"
rsync -a "$ROOT/app/dist" "$TREE/app/"

# Voice model (small, needed for speech).
if [[ -d "$ROOT/server/data/voices" ]]; then
  rsync -a "$ROOT/server/data/voices" "$TREE/data/"
fi
if [[ -d "$ROOT/server/data/avatar" ]]; then
  rsync -a "$ROOT/server/data/avatar" "$TREE/data/"
fi

# Configuration ships as .env.example only. The installer copies the owner's
# protected ~/.config/xera/xera.env into the installed tree, so the archive
# never contains API keys.

say "app tree is $(du -sh "$TREE" | cut -f1)"

say "packing $NAME"
rm -rf "$OUT/$NAME"
mkdir -p "$OUT/$NAME/app"
rsync -a "$TREE/" "$OUT/$NAME/app/"
install -m 755 "$ROOT/app/src-tauri/target/release/xera" "$OUT/$NAME/xera"
install -m 755 "$ROOT/scripts/install.sh" "$OUT/$NAME/install.sh"
cp "$ROOT/app/src-tauri/icons/128x128.png" "$OUT/$NAME/icon.png" 2>/dev/null || true

tar -C "$OUT" --zstd -cf "$OUT/$NAME.tar.zst" "$NAME"
rm -rf "$OUT/$NAME"

say "done"
ls -lh "$OUT/$NAME.tar.zst"
echo
echo "Install with:"
echo "  tar -xf $NAME.tar.zst && cd $NAME && ./install.sh"
