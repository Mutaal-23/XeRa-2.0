#!/usr/bin/env bash
# Build a distributable XeRa install.
#
# Produces one archive holding the desktop binary, the Python service with its
# virtualenv, the voice models, the avatar reference, the config, the backup
# scripts and an installer. Unpack it anywhere and run ./install.sh — no root,
# no system Python, no package manager.
#
#   scripts/package.sh          # create the venv if needed, build UI and app
#   scripts/package.sh --no-ui  # reuse the existing app/dist
#
# The archive contains no API keys and no runtime state (no .env, database,
# generated images or backups). The installer reads the owner's protected
# ~/.config/xera/xera.env and rewrites absolute voice paths for the installed
# tree. Keep the artifact private anyway: it contains your persona and project.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TREE="$ROOT/app/src-tauri/sidecar"
OUT="$ROOT/dist"
VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ROOT/app/src-tauri/tauri.conf.json")"
NAME="XeRa-$VERSION-x86_64"
SKIP_UI=0
if [[ "${1:-}" == "--no-ui" ]]; then
  SKIP_UI=1
fi

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die() { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

for tool in python3 npm cargo rsync tar zstd; do
  command -v "$tool" >/dev/null 2>&1 || die "required build tool missing: $tool"
done

# A clean checkout has no virtualenv. Build one from the declared dependencies
# and the constraint set, so the packaged service is runnable without the owner
# having run the quick start first.
if [[ ! -x "$ROOT/server/.venv/bin/python" ]]; then
  say "creating server virtualenv"
  python3 -m venv "$ROOT/server/.venv"
  pip_args=(-e "server[voice]")
  if [[ -f "$ROOT/server/constraints.txt" ]]; then
    pip_args+=(-c "server/constraints.txt")
  fi
  (cd "$ROOT" && server/.venv/bin/pip install -q --disable-pip-version-check "${pip_args[@]}")
else
  for module in piper fastembed; do
    if ! "$ROOT/server/.venv/bin/python" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('$module') else 1)"; then
      warn "server venv lacks $module; audible voice or semantic recall will be absent"
    fi
  done
fi

if [[ ! -d "$ROOT/app/node_modules" ]]; then
  say "installing UI dependencies"
  (cd "$ROOT/app" && npm ci --silent) || (cd "$ROOT/app" && npm install --silent)
fi

if [[ $SKIP_UI -eq 0 || ! -f "$ROOT/app/dist/index.html" ]]; then
  say "building UI"
  (cd "$ROOT/app" && npm run build)
fi

say "assembling the app tree (sidecar)"
rm -rf "$TREE"
mkdir -p "$TREE/data" "$TREE/scripts"

# Service + virtualenv. State, secrets and caches are never packaged.
rsync -a \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' \
  --exclude '.ruff_cache' --exclude '*.egg-info' \
  --exclude 'tests' --exclude 'data' --exclude '*.db' --exclude '*.db-*' \
  --exclude 'backups' --exclude 'images' --exclude 'reset-backups' \
  --exclude '.env' --exclude '*.key' \
  "$ROOT/server" "$TREE/"

find "$TREE/server/.venv" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$TREE/server/.venv" -name '*.pyc' -delete 2>/dev/null || true

rsync -a "$ROOT/config" "$TREE/"
rsync -a "$ROOT/persona" "$TREE/"
rsync -a "$ROOT/docs" "$TREE/"
install -m 755 "$ROOT/scripts/backup-db.sh" "$ROOT/scripts/restore-db.sh" "$TREE/scripts/"

# The built UI is served by the service, not only loaded inside the window.
mkdir -p "$TREE/app"
rsync -a "$ROOT/app/dist" "$TREE/app/"

# Voice models and the canonical avatar reference ship with the app. Generated
# selfies never do: they are owner state and live in the external state dir.
if [[ -d "$ROOT/server/data/voices" ]]; then
  rsync -a "$ROOT/server/data/voices" "$TREE/data/"
else
  warn "no voices in server/data/voices; the package will start without audible TTS"
fi
if [[ -d "$ROOT/server/data/avatar" ]]; then
  rsync -a "$ROOT/server/data/avatar" "$TREE/data/"
else
  warn "no avatar reference; selfies fall back to text-only generation"
fi

say "app tree is $(du -sh "$TREE" | cut -f1)"

# Build after the sidecar exists so a bundle that lists `sidecar` as a resource
# still resolves on a clean checkout. --no-bundle keeps the binary on its own;
# the portable tree beside it is what install.sh copies.
say "building the desktop binary"
(cd "$ROOT/app" && npx tauri build --no-bundle)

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
