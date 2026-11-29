#!/usr/bin/env bash
# Regenerate server/constraints.txt from a clean virtualenv.
#
#   scripts/lock-deps.sh
#
# Installs the declared base, voice and dev extras, then keeps only direct
# dependencies at their resolved versions. Run this after changing
# server/pyproject.toml's dependency lists, on the oldest Python you support.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/server/constraints.txt"
TMP="$(mktemp -d "${TMPDIR:-/tmp/opencode}/xera-lock-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

python3 -m venv "$TMP/venv"
"$TMP/venv/bin/pip" install -q --upgrade pip
(cd "$ROOT" && "$TMP/venv/bin/pip" install -q -e "server[voice,dev]")
"$TMP/venv/bin/pip" freeze --exclude-editable > "$TMP/freeze.txt"

python3 - "$TMP/freeze.txt" "$OUT" <<'PY'
import re
import sys
from pathlib import Path

declared = {
    "fastapi",
    "uvicorn",
    "pydantic",
    "pydantic-settings",
    "httpx",
    "pyyaml",
    "piper-tts",
    "fastembed",
    "numpy",
    "faster-whisper",
    "pytest",
    "ruff",
}

def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()

pins: dict[str, str] = {}
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    match = re.match(r"^([A-Za-z0-9_.-]+)==([^;\s]+)", line)
    if not match:
        continue
    key = normalize(match.group(1))
    if key in declared:
        pins[key] = f"{match.group(1)}=={match.group(2)}"

missing = sorted(declared - pins.keys())
if missing:
    raise SystemExit(f"could not resolve declared dependencies: {', '.join(missing)}")

header = f"""# Pinned direct dependencies for repeatable installs.
#
# Used by scripts/deploy-oracle.sh and CI:
#   pip install -e ".[voice,dev]" -c server/constraints.txt
#
# Only declared dependencies are pinned; pip still resolves their transitive
# dependencies. Regenerate on a clean machine with scripts/lock-deps.sh.
# Do not hand-edit: change pyproject.toml, then regenerate.
"""
body = "\n".join(pins[key] for key in sorted(pins))
Path(sys.argv[2]).write_text(header + body + "\n", encoding="utf-8")
print(f"wrote {sys.argv[2]}")
PY

cat "$OUT"
