#!/usr/bin/env bash
# Start the Hera integration service and UI together.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -x "$root/server/.venv/bin/uvicorn" ]; then
  echo "server/.venv missing. Run: cd server && python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
  exit 1
fi

if [ ! -d "$root/app/node_modules" ]; then
  echo "app/node_modules missing. Run: cd app && npm install" >&2
  exit 1
fi

cleanup() {
  kill 0 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd "$root/server" && .venv/bin/uvicorn hera.main:app --reload --host 127.0.0.1 --port 8787) &
(cd "$root/app" && npm run dev) &

wait
