"""Avatar endpoint: what she is wearing right now.

The client renders the returned model; it never chooses the outfit.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from hera.state import get_memory
from hera.wardrobe import payload, sync

router = APIRouter(prefix="/api/v1", tags=["avatar"])


@router.get("/avatar")
def avatar(agent: str = "hera") -> dict:
    """What this agent is wearing. Hera by default, or ?agent=xeno."""
    if agent not in ("hera", "xeno"):
        raise HTTPException(status_code=404, detail=f"unknown agent: {agent}")
    key, _ = sync(get_memory(), agent=agent)
    return payload(key, agent=agent)
