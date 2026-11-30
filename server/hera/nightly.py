"""Nightly memory extraction.

Mine durable facts about the user from the raw journal, behind a cursor. The
cursor means each run reprocesses only new entries; without it, every run would
re-extract the same conversation and duplicate facts.

Facts written here carry ``source="nightly"`` and reduced confidence, so the
owner can tell learned facts from explicitly stated ones. A nightly guess can
never retire an explicit fact or a correction: the store refuses to retire a
fact with a higher confidence than the incoming one.

Scratch-agent rows (interns) are working notes, not personal memory, so they
are never mined. A provider turn that returns malformed or empty output leaves
the cursor where it was, so the same entries are retried instead of being
silently skipped.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from hera.llm import Message, OpenAICompatible
from hera.memory import EXTRACT_CURSOR_KEY, MemoryStore, scratch_agent_ids

log = logging.getLogger("hera.nightly")

CURSOR_KEY = EXTRACT_CURSOR_KEY
NIGHTLY_CONFIDENCE = 0.7

EXTRACT_SYSTEM = (
    "You extract durable facts about the user from conversation turns.\n"
    'Return only a JSON array of objects with "attribute" and "value" keys.\n'
    "Include only explicit, verifiable facts stated by or about the user: name, "
    "preferences, deadlines, plans, relationships, location, dislikes.\n"
    "Do not infer, generalise, or invent. Skip opinions and chit-chat.\n"
    "Return [] if there are none. Do not add prose or markdown."
)


@dataclass
class Result:
    scanned: int
    written: int
    cursor: int
    skipped: int = 0
    ok: bool = True


def _parse_facts(text: str) -> list[dict[str, str]] | None:
    """Best-effort parse of a JSON array, tolerating markdown fences and prose.

    Returns ``None`` when no JSON array can be recovered at all, which means
    the provider failed; a valid ``[]`` returns an empty list and means "no
    facts in these entries".
    """
    t = (text or "").strip()
    if not t:
        return None
    if t.startswith("```"):
        parts = t.split("```")
        t = parts[1] if len(parts) >= 2 else t
    t = t.strip()
    if t.startswith("json"):
        t = t[4:].lstrip()
    start = t.find("[")
    end = t.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(t[start : end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    facts: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        attribute = " ".join(str(item.get("attribute", "")).split())
        value = " ".join(str(item.get("value", "")).split())
        if attribute and value and len(attribute) <= 80 and len(value) <= 500:
            facts.append({"attribute": attribute, "value": value})
    return facts


def extract_facts(
    memory: MemoryStore,
    provider: OpenAICompatible,
    *,
    limit: int = 50,
) -> Result:
    cursor = int(memory.meta_get(CURSOR_KEY, "0") or "0")
    rows = memory.journal_since(cursor, limit)
    if not rows:
        return Result(scanned=0, written=0, cursor=cursor)

    last_id = rows[-1]["id"]
    scratch = scratch_agent_ids()
    eligible = [
        row for row in rows if str(row.get("agent_id") or "hera").lower() not in scratch
    ]
    skipped = len(rows) - len(eligible)
    if not eligible:
        # Only scratchpad rows: nothing to learn, but there is no reason to
        # scan them again tomorrow.
        memory.meta_set(CURSOR_KEY, str(last_id))
        return Result(scanned=0, written=0, cursor=last_id, skipped=skipped)

    transcript = "\n".join(f"[{row['id']}] {row['entry']}" for row in eligible)
    result = provider.complete(
        [Message("system", EXTRACT_SYSTEM), Message("user", transcript)]
    )
    facts = _parse_facts(getattr(result, "content", "") or "")
    if facts is None:
        log.warning(
            "nightly extraction got unusable provider output; cursor stays at %s", cursor
        )
        return Result(
            scanned=len(eligible), written=0, cursor=cursor, skipped=skipped, ok=False
        )

    entity = memory.ensure_entity("user")
    written = 0
    for fact in facts:
        _, changed = memory.set_current_fact(
            entity,
            fact["attribute"],
            fact["value"],
            source="nightly",
            confidence=NIGHTLY_CONFIDENCE,
        )
        if changed:
            memory.audit_append("nightly", "fact.add", f"{fact['attribute']}={fact['value']}")
            written += 1

    memory.meta_set(CURSOR_KEY, str(last_id))
    # Bound the graph on the same cadence: purge retired edges past retention.
    # Current edges (including every explicit claim) are never touched.
    graph = memory.relations_compact(dry_run=False)
    if graph["deleted"] or graph["retired"]:
        memory.audit_append(
            "nightly",
            "memory.compact_relations",
            f"deleted={graph['deleted']};retired={graph['retired']}",
        )
    return Result(
        scanned=len(eligible), written=written, cursor=last_id, skipped=skipped
    )
