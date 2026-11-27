"""Read-only inspection endpoints for the UI.

Memory, the agent roster and pending approvals are surfaced here so the client
can show them without embedding any of it in a prompt or a page.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from hera.agents import load as load_agents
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


class CorrectFact(BaseModel):
    value: str = Field(min_length=1, max_length=500)


@router.post("/memory/facts/{fact_id}/correct")
def correct_fact(fact_id: int, body: CorrectFact) -> dict:
    memory = get_memory()
    try:
        new_id = memory.correct_fact(fact_id, body.value.strip())
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown fact") from None
    memory.audit_append("user", "memory.correct", f"{fact_id}->{new_id}")
    return {"id": new_id, "value": body.value.strip()}


@router.get("/memory/journal")
def memory_journal(limit: int = Query(default=20, ge=1, le=100)) -> dict:
    return {"entries": get_memory().journal_recent(limit)}


@router.get("/approvals")
def list_approvals() -> dict:
    return {"approvals": get_memory().approvals_pending()}
