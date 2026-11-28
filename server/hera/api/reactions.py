"""Reactions: a short in-character line when she is poked.

Not a turn. Nothing is written to memory and nothing is spoken unless the
client asks for it; this only exists so touching her gets *her* answer instead
of a canned string.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from hera.behavior import director
from hera.events import bus
from hera.lanes import build
from hera.persona import Mode, compile_system, load_persona

router = APIRouter(prefix="/api/v1/reactions", tags=["reactions"])

REGIONS = {
    "head": "on the head",
    "chest": "on the chest",
    "arm": "on the arm",
    "body": "on the waist",
}

PROMPT = (
    "The owner just poked you {where}. Say one short, natural line in character "
    "— surprise, teasing, or warmth. No stage directions, no narration, "
    "no quotation marks. One sentence, under 15 words."
)


class Poke(BaseModel):
    region: str = Field(default="body")
    agent: str = Field(default="hera")
    session_id: str | None = None


class Reaction(BaseModel):
    text: str


@router.post("", response_model=Reaction)
async def react(body: Poke) -> Reaction:
    where = REGIONS.get(body.region, REGIONS["body"])
    if body.session_id and bus.has_session(body.session_id):
        for decision in director.touch(body.session_id, body.agent, body.region):
            await bus.publish(decision.event_type, body.session_id, decision.payload)
    try:
        lane = build(body.agent if body.agent in ("hera", "xeno") else "hera")
    except (RuntimeError, KeyError):
        raise HTTPException(status_code=503, detail="no voice lane configured") from None

    system = compile_system(load_persona(), Mode.NORMAL)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": PROMPT.format(where=where)},
    ]
    try:
        completion = await asyncio.to_thread(lambda: lane.complete(messages, max_tokens=60))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)[:120]) from exc

    text = " ".join(completion.content.split())
    if not text:
        raise HTTPException(status_code=503, detail="empty reaction")
    return Reaction(text=text.strip('"').strip())
