"""Nightly memory extraction.

Mine durable facts about the user from the raw journal, behind a cursor. The
cursor means each run reprocesses only new entries; without it, every run would
re-extract the same conversation and duplicate facts.

Facts written here carry ``source="nightly"`` and reduced confidence, so the
owner can tell learned facts from explicitly stated ones.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from hera.llm import Message, OpenAICompatible
from hera.memory import MemoryStore

CURSOR_KEY = "extract_cursor"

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


def _parse_facts(text: str) -> list[dict[str, str]]:
    """Best-effort parse of a JSON array, tolerating markdown fences and prose."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if t.count("```") >= 2 else t
    if t.startswith("json"):
        t = t[4:].lstrip()
    start = t.find("[")
    end = t.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        data = json.loads(t[start : end + 1])
    except json.JSONDecodeError:
        return []
    facts: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        attribute = str(item.get("attribute", "")).strip()
        value = str(item.get("value", "")).strip()
        if attribute and value and len(value) <= 500:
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

    transcript = "\n".join(f"[{row['id']}] {row['entry']}" for row in rows)
    result = provider.complete(
        [Message("system", EXTRACT_SYSTEM), Message("user", transcript)]
    )
    facts = _parse_facts(result.content)

    entity = memory.ensure_entity("user")
    written = 0
    for fact in facts:
        if not memory.has_current_fact(entity, fact["attribute"], fact["value"]):
            memory.add_fact(
                entity,
                fact["attribute"],
                fact["value"],
                source="nightly",
                confidence=0.7,
            )
            memory.audit_append("nightly", "fact.add", f"{fact['attribute']}={fact['value']}")
            written += 1

    last_id = rows[-1]["id"]
    memory.meta_set(CURSOR_KEY, str(last_id))
    return Result(scanned=len(rows), written=written, cursor=last_id)
