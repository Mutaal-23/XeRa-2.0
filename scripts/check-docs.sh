#!/usr/bin/env bash
# Static documentation checks used by CI and by hand.
#
#   scripts/check-docs.sh
#
# Verifies that required documents exist, decision IDs are contiguous and
# unique, internal links resolve, referenced scripts exist, and current-state
# docs do not name retired providers.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

fail=0
note() { printf '%s\n' "$*"; }
bad() { printf 'FAIL: %s\n' "$*" >&2; fail=1; }

required=(
  README.md
  docs/00-vision.md
  docs/01-architecture.md
  docs/02-decisions.md
  docs/03-roadmap.md
  docs/04-risks.md
  docs/05-cost-model.md
  docs/06-sources.md
  docs/07-open-questions.md
  docs/08-persona-and-memory.md
  docs/09-agents.md
  docs/10-api.md
  docs/11-roamies-analysis.md
  docs/12-scheduler.md
  docs/13-two-mind-hera.md
  docs/14-perception.md
  docs/15-tools.md
  docs/16-semantic-and-voice.md
  docs/17-avatar.md
  docs/18-operations.md
  docs/19-reliability-checklist.md
  docs/20-capability-status.md
)
for file in "${required[@]}"; do
  [[ -f "$file" ]] || bad "missing required document: $file"
done

python3 - <<'PY' || fail=1
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(".")
problems: list[str] = []

decisions = (root / "docs/02-decisions.md").read_text(encoding="utf-8")
main, _, tail = decisions.partition("## Decision records now closed")
main_ids = [int(m) for m in re.findall(r"\*\*D-(\d{3})", main)]
tail_ids = [int(m) for m in re.findall(r"\*\*D-(\d{3})", tail)]
seen: set[int] = set()
for value in main_ids:
    if value in seen:
        problems.append(f"D-{value:03d} is defined more than once")
    seen.add(value)
defined = seen | set(tail_ids)
if defined:
    expected = set(range(1, max(defined) + 1))
    for value in sorted(expected - defined):
        problems.append(f"D-{value:03d} is missing from docs/02-decisions.md")

capability_doc = (root / "docs/20-capability-status.md").read_text(encoding="utf-8")
capability_rows = re.findall(
    r"^\| ((?:CORE|MEM|VOICE|CLIENT|OPS)-\d{2}) \| .*? \| (Working|Partial|Broken/degraded|Missing/planned) \|",
    capability_doc,
    re.MULTILINE,
)
capability_ids = [row[0] for row in capability_rows]
if len(capability_rows) != 100:
    problems.append(f"capability matrix must contain 100 rows, found {len(capability_rows)}")
if len(set(capability_ids)) != len(capability_ids):
    problems.append("capability matrix contains duplicate IDs")
actual_counts = Counter(row[1] for row in capability_rows)
declared_counts = {
    status: int(count)
    for status, count in re.findall(
        r"^\| (Working|Partial|Broken/degraded|Missing/planned) \| (\d+) \|",
        capability_doc,
        re.MULTILINE,
    )
}
if declared_counts != actual_counts:
    problems.append(f"capability summary counts {declared_counts} do not match rows {actual_counts}")
for prefix in ("CORE", "MEM", "VOICE", "CLIENT", "OPS"):
    expected = {f"{prefix}-{index:02d}" for index in range(1, 21)}
    actual = {item for item in capability_ids if item.startswith(f"{prefix}-")}
    if actual != expected:
        problems.append(f"capability matrix IDs do not match {prefix}-01..{prefix}-20")

link = re.compile(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)")
script = re.compile(r"(?:^|[\s(`])((?:server/)?scripts/[A-Za-z0-9_.-]+\.(?:sh|py))")
for path in [root / "README.md", *sorted((root / "docs").glob("*.md"))]:
    body = path.read_text(encoding="utf-8")
    base = path.parent
    for target in set(link.findall(body)):
        if target.startswith(("http://", "https://")):
            continue
        candidate = (base / target).resolve()
        if not candidate.exists():
            problems.append(f"{path}: link target does not exist: {target}")
    for token in set(script.findall(body)):
        if not (root / token).exists() and not (root / "server" / token).exists():
            problems.append(f"{path}: referenced script does not exist: {token}")

for problem in problems:
    print(f"FAIL: {problem}", file=sys.stderr)
raise SystemExit(1 if problems else 0)
PY

# Current-state documents must not advertise retired providers. History lives
# in docs/02-decisions.md, which is intentionally excluded.
current=(README.md docs/01-architecture.md docs/03-roadmap.md \
  docs/09-agents.md docs/13-two-mind-hera.md docs/16-semantic-and-voice.md docs/17-avatar.md)
stale='Hermes Agent is the leading|Kokoro|sherpa-onnx|Silero|Infermatic|Cydonia|OpenCode Go'
for file in "${current[@]}"; do
  [[ -f "$file" ]] || continue
  if matches="$(grep -nE "$stale" "$file" || true)" && [[ -n "$matches" ]]; then
    printf 'FAIL: %s names a retired provider:\n%s\n' "$file" "$matches" >&2
    fail=1
  fi
done

if ((fail)); then
  exit 1
fi
note "docs ok: ${#required[@]} required files, contiguous decisions, links and scripts resolve"
