#!/usr/bin/env bash
# Run XeRa as one app: build the UI if needed, serve it and the API from one
# process, then open the browser. Use --no-open for a headless start.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${HERA_PORT:-8787}"
host="${HERA_HOST:-0.0.0.0}"   # 0.0.0.0 so a phone on the same network can reach it

if [ ! -x "$root/server/.venv/bin/uvicorn" ]; then
  echo "server/.venv missing. See README quick start." >&2
  exit 1
fi

if [ ! -f "$root/app/dist/index.html" ]; then
  echo "Building the UI once…"
  (cd "$root/app" && npm install --silent && npm run build)
fi

if [ "${1:-}" != "--no-open" ]; then
  ( sleep 2; xdg-open "http://127.0.0.1:${port}" >/dev/null 2>&1 || true ) &
fi

echo "XeRa on http://127.0.0.1:${port}  (LAN: http://$(hostname -I 2>/dev/null | awk '{print $1}'):${port})"
cd "$root/server"
exec .venv/bin/uvicorn hera.main:app --host "$host" --port "$port"
