"""Deterministic immediate writes for explicit owner memory requests."""

from __future__ import annotations

import re

from hera.memory import MemoryStore

_REMEMBER = re.compile(r"\bremember(?:\s+that)?\s+(.+?)\s*[.!?]?$", re.IGNORECASE | re.DOTALL)
_SECRET = re.compile(
    r"\b(password|passwd|api[ _-]?key|access[ _-]?token|secret|private[ _-]?key|credential)\b",
    re.IGNORECASE,
)


def parse_explicit_memory(text: str) -> dict[str, str] | None:
    """Parse common durable statements without a model call.

    Unstructured but safe requests become a dated ``note`` rather than being
    lost. Credential-like statements are never written to memory.
    """
    match = _REMEMBER.search(text.strip())
    if not match:
        return None
    content = match.group(1).strip().strip("\"'")
    if not content or len(content) > 500 or _SECRET.search(content):
        return None

    patterns = (
        (r"^my\s+(.+?)\s+(?:is|are)\s+(.+)$", "my"),
        (r"^i\s+(?:live|am based)\s+in\s+(.+)$", "location"),
        (r"^i\s+(?:like|love|prefer)\s+(.+)$", "likes"),
        (r"^i\s+(?:hate|dislike)\s+(.+)$", "dislikes"),
        (r"^i\s+(?:don't|do not)\s+like\s+(.+)$", "dislikes"),
        (r"^the\s+(.+?)\s+(?:is|are)\s+(.+)$", "the"),
    )
    for pattern, kind in patterns:
        found = re.match(pattern, content, re.IGNORECASE)
        if not found:
            continue
        if kind == "my" or kind == "the":
            attribute, value = found.group(1), found.group(2)
        else:
            attribute, value = kind, found.group(1)
        attribute = re.sub(r"\s+", " ", attribute.strip().lower())[:80]
        value = re.sub(r"\s+", " ", value.strip())[:500]
        if attribute and value:
            return {"attribute": attribute, "value": value, "text": content}

    return {"attribute": "note", "value": content, "text": content}


def remember_explicit(memory: MemoryStore, text: str) -> tuple[int, bool] | None:
    """Store an explicit request immediately, retiring conflicting values."""
    parsed = parse_explicit_memory(text)
    if parsed is None:
        return None
    entity = memory.ensure_entity("user")
    if parsed["attribute"] == "note":
        journal_id = memory.journal_add(
            f"explicit memory: {parsed['value']}", agent_id="hera", importance=1.0
        )
        memory.audit_append("hera", "memory.note", parsed["value"][:200])
        return journal_id, True
    fact_id, changed = memory.set_current_fact(
        entity,
        parsed["attribute"],
        parsed["value"],
        source="explicit",
        confidence=1.0,
    )
    if changed:
        memory.audit_append(
            "hera",
            "fact.remember",
            f"{parsed['attribute']}={parsed['value']}"[:200],
        )
    return fact_id, changed
