"""Read-only inspection endpoints for the UI.

Memory, the agent roster and pending approvals are surfaced here so the client
can show them without embedding any of it in a prompt or a page.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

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
                "source": fact.source,
                "confidence": fact.confidence,
            }
            for fact in facts
        ]
    }


@router.get("/memory/journal")
def memory_journal(limit: int = Query(default=20, ge=1, le=100)) -> dict:
    return {"entries": get_memory().journal_recent(limit)}


@router.get("/approvals")
def list_approvals() -> dict:
    return {"approvals": get_memory().approvals_pending()}
