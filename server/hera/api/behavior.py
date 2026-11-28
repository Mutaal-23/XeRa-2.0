"""Client facts and snapshots for the service-side Behavior Director."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from hera.behavior import director
from hera.events import bus

router = APIRouter(prefix="/api/v1/sessions", tags=["behavior"])


class BehaviorFact(BaseModel):
    fact: Literal[
        "listening",
        "not_listening",
        "transcribing",
        "speech_started",
        "speech_ended",
        "speech_interrupted",
    ]
    agent: str = Field(default="hera", max_length=32)


@router.post("/{session_id}/behavior")
async def report_behavior(session_id: str, body: BehaviorFact) -> dict:
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")
    decisions = director.fact(session_id, body.agent, body.fact)
    for decision in decisions:
        await bus.publish(decision.event_type, session_id, decision.payload)
    return director.snapshot(session_id, body.agent)


@router.get("/{session_id}/behavior")
def behavior_snapshot(session_id: str, agent: str = "hera") -> dict:
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")
    return director.snapshot(session_id, agent)
