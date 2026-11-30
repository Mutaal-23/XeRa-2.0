"""Inspection and owner-control endpoints for the UI.

Memory, the agent roster and pending approvals are surfaced here so the client
can show them without embedding any of it in a prompt or a page. Deleting a
fact, a chat or a journal row is the owner's right, so each such action is
recorded in the hash-chained audit log.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from hera.agents import load as load_agents
from hera.memory import JOURNAL_COMPACT_LIMIT, JOURNAL_KEEP_RECENT
from hera.state import get_memory

router = APIRouter(prefix="/api/v1", tags=["inspect"])


@router.get("/agents")
def list_agents() -> dict:
    roster = load_agents()
    return {
        "agents": [
            {
                "name": agent.name,
                "relation": agent.relation,
                "role": agent.role,
                "privacy_scope": agent.privacy_scope,
                "lane": agent.lane,
                "model": agent.model,
            }
            for agent in sorted(roster.values(), key=lambda a: a.name)
        ]
    }


@router.get("/memory/profile")
def memory_profile() -> dict:
    facts = get_memory().profile("user")
    return {
        "facts": [
            {
                "attribute": fact.attribute,
                "value": fact.value,
                "id": fact.id,
                "source": fact.source,
                "confidence": fact.confidence,
            }
            for fact in facts
        ]
    }


@router.get("/memory/export")
def memory_export(
    journal_limit: int = Query(default=1000, ge=1, le=5000),
    include_chats: bool = False,
    chat_limit: int = Query(default=400, ge=1, le=2000),
) -> dict:
    """Everything the owner's memory holds, as portable JSON."""
    return get_memory().export_owner(
        journal_limit=journal_limit,
        include_chats=include_chats,
        chat_limit=chat_limit,
    )


class CorrectFact(BaseModel):
    value: str = Field(min_length=1, max_length=500)


@router.post("/memory/facts/{fact_id}/correct")
def correct_fact(fact_id: int, body: CorrectFact) -> dict:
    memory = get_memory()
    value = body.value.strip()
    if not value:
        raise HTTPException(status_code=422, detail="value is required")
    try:
        new_id = memory.correct_fact(fact_id, value)
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown fact") from None
    memory.audit_append("user", "memory.correct", f"{fact_id}->{new_id}")
    return {"id": new_id, "value": value}


@router.delete("/memory/facts/{fact_id}")
def forget_fact(fact_id: int) -> dict:
    memory = get_memory()
    if not memory.delete_fact(fact_id):
        raise HTTPException(status_code=404, detail="unknown fact")
    memory.audit_append("user", "memory.forget_fact", str(fact_id))
    return {"id": fact_id, "deleted": True}


@router.get("/memory/journal")
def memory_journal(limit: int = Query(default=20, ge=1, le=100)) -> dict:
    return {"entries": get_memory().journal_recent(limit)}


class RelationCreate(BaseModel):
    source: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)
    relation_type: str = Field(min_length=1, max_length=64)
    attributes: dict[str, object] | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    agent_id: str = Field(default="hera", min_length=1, max_length=64)


class CompactRelations(BaseModel):
    retired_keep_days: int = Field(default=365, ge=0, le=3650)
    stale_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    stale_days: int = Field(default=180, ge=1, le=3650)
    agent_ids: list[str] | None = None
    limit: int = Field(default=500, ge=1, le=500)
    dry_run: bool = True

    def agent_scope(self) -> list[str] | None:
        if not self.agent_ids:
            return None
        return sorted({agent.strip().lower() for agent in self.agent_ids if agent.strip()})


@router.get("/memory/relations")
def list_relations(
    entity: str | None = None,
    direction: str = Query(default="both", pattern="^(out|in|both)$"),
    relation_type: str | None = None,
    agent_id: str | None = None,
    include_retired: bool = False,
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Stored graph edges, filtered and bounded; retired history is opt-in."""
    try:
        relations = get_memory().relations_list(
            entity=entity,
            direction=direction,
            relation_type=relation_type,
            agent_id=agent_id,
            include_retired=include_retired,
            min_confidence=min_confidence,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"relations": relations}


@router.post("/memory/relations")
def create_relation(body: RelationCreate) -> dict:
    memory = get_memory()
    try:
        relation_id, changed = memory.add_relation(
            body.source.strip(),
            body.target.strip(),
            body.relation_type,
            attributes=body.attributes,
            confidence=body.confidence,
            origin="explicit",
            agent_id=body.agent_id.strip(),
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail=f"unknown entity: {exc.args[0]}"
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if changed:
        memory.audit_append(
            "user",
            "memory.relation_add",
            f"{body.source.strip()}-{body.relation_type}->{body.target.strip()}"[:200],
        )
    return {"id": relation_id, "created": changed}


@router.post("/memory/relations/compact")
def compact_relations(body: CompactRelations | None = None) -> dict:
    """Purge retired edges past retention; current explicit edges stay."""
    request = body or CompactRelations()
    memory = get_memory()
    result = memory.relations_compact(
        retired_keep_days=request.retired_keep_days,
        stale_confidence=request.stale_confidence,
        stale_days=request.stale_days,
        agent_ids=request.agent_scope(),
        limit=request.limit,
        dry_run=request.dry_run,
    )
    if not request.dry_run and (result["retired"] or result["deleted"]):
        memory.audit_append(
            "user",
            "memory.compact_relations",
            f"deleted={result['deleted']};retired={result['retired']};"
            f"keep_days={request.retired_keep_days};agents={result['agent_ids']}",
        )
    return result


@router.post("/memory/relations/{relation_id}/retire")
def retire_relation(relation_id: int) -> dict:
    memory = get_memory()
    if not memory.retire_relation(relation_id):
        raise HTTPException(status_code=404, detail="unknown current relation")
    memory.audit_append("user", "memory.relation_retire", str(relation_id))
    return {"id": relation_id, "retired": True}


@router.delete("/memory/relations/{relation_id}")
def forget_relation(relation_id: int) -> dict:
    memory = get_memory()
    if not memory.delete_relation(relation_id):
        raise HTTPException(status_code=404, detail="unknown relation")
    memory.audit_append("user", "memory.relation_delete", str(relation_id))
    return {"id": relation_id, "deleted": True}


@router.delete("/memory/journal/{journal_id}")
def forget_journal(journal_id: int) -> dict:
    memory = get_memory()
    if not memory.journal_delete(journal_id):
        raise HTTPException(status_code=404, detail="unknown journal entry")
    memory.audit_append("user", "memory.forget_journal", str(journal_id))
    return {"id": journal_id, "deleted": True}


class CompactJournal(BaseModel):
    # The endpoint is dry-run by default; when applied it also defaults to
    # keeping anything younger than 30 days.
    keep_days: int | None = Field(default=30, ge=0, le=3650)
    keep_recent: int = Field(default=JOURNAL_KEEP_RECENT, ge=0, le=10_000)
    limit: int = Field(default=JOURNAL_COMPACT_LIMIT, ge=1, le=5000)
    agent_ids: list[str] | None = None
    dry_run: bool = True

    def agent_scope(self) -> list[str] | None:
        if not self.agent_ids:
            return None
        return sorted({agent.strip().lower() for agent in self.agent_ids if agent.strip()})


@router.post("/memory/journal/compact")
def compact_journal(body: CompactJournal | None = None) -> dict:
    """Drop low-value journal rows; durable facts and explicit memories stay."""
    request = body or CompactJournal()
    memory = get_memory()
    result = memory.journal_compact(
        keep_days=request.keep_days,
        keep_recent=request.keep_recent,
        agent_ids=request.agent_scope(),
        limit=request.limit,
        dry_run=request.dry_run,
    )
    if not request.dry_run and result["deleted"]:
        memory.audit_append(
            "user",
            "memory.compact_journal",
            f"deleted={result['deleted']};keep_days={request.keep_days};"
            f"keep_recent={request.keep_recent};agents={result['agent_ids']}",
        )
    return result


@router.delete("/memory/messages/{message_id}")
def forget_message(message_id: int) -> dict:
    memory = get_memory()
    if not memory.delete_message(message_id):
        raise HTTPException(status_code=404, detail="unknown message")
    memory.audit_append("user", "memory.forget_message", str(message_id))
    return {"id": message_id, "deleted": True}


@router.delete("/memory/chats/{session_id}")
def forget_chat(session_id: str) -> dict:
    memory = get_memory()
    deleted = memory.delete_chat(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="unknown chat")
    memory.audit_append("user", "memory.forget_chat", f"{session_id}:{deleted}")
    return {"session_id": session_id, "deleted": deleted}


@router.get("/approvals")
def list_approvals() -> dict:
    memory = get_memory()
    approvals = memory.approvals_pending()
    for approval in approvals:
        raw = memory.meta_get(f"pending_turn:{approval['id']}")
        if not raw:
            continue
        try:
            pending = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(pending, dict):
            approval["session_id"] = pending.get("session_id")
            approval["agent"] = pending.get("agent")
    return {"approvals": approvals}
