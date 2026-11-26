#!/usr/bin/env bash
# Build the desktop app: UI bundle, then the Tauri binary.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$root/app"
npm install --silent
npm run build
npx tauri build --no-bundle

binary="$root/app/src-tauri/target/release/xera"
echo
echo "Built: $binary"
echo "Launch it from the app menu (XeRa) or run:"
echo "  $binary"
