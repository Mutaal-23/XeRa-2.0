"""Turns: the streaming conversation endpoint.

POST /api/v1/turns streams the answer as Server-Sent Events
(``turn.started``, ``turn.token``, ``turn.ended``) and publishes the same
events to the session timeline so every surface stays consistent.

The caller consumes either this stream or the shared
``/api/v1/sessions/{id}/events`` stream — not both for the same turn.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from hera.agents import get as get_agent
from hera.classify import detect_mode, detect_reasoning
from hera.events import Event, EventType, bus
from hera.lanes import build as build_lane
from hera.orchestration import build_plan, new_turn_id, run_turn
from hera.persona import Mode
from hera.state import get_memory, get_persona

log = logging.getLogger("hera.turns")

router = APIRouter(prefix="/api/v1/turns", tags=["turns"])


class TurnRequest(BaseModel):
    session_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    agent: str = "hera"
    mode: str | None = None
    reasoning_effort: str | None = None


def _mode(raw: str) -> Mode:
    try:
        return Mode(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"unknown mode: {raw}") from None


def _format(event: Event) -> str:
    return f"event: {event.type.value}\ndata: {event.to_json()}\n\n"


@router.post("", status_code=status.HTTP_200_OK)
async def create_turn(body: TurnRequest) -> StreamingResponse:
    if not bus.has_session(body.session_id):
        raise HTTPException(status_code=404, detail="unknown session")

    try:
        get_agent(body.agent)
    except KeyError:
        raise HTTPException(status_code=422, detail=f"unknown agent: {body.agent}") from None

    provider = build_lane(body.agent)
    memory = get_memory()
    persona = get_persona()
    turn_id = new_turn_id()

    mode = _mode(body.mode) if body.mode else detect_mode(body.text)
    reasoning = body.reasoning_effort if body.reasoning_effort else detect_reasoning(body.text)

    plan = build_plan(
        question=body.text,
        persona=persona,
        memory=memory,
        agent=body.agent,
        mode=mode,
        reasoning_effort=reasoning,
        history=memory.recent_messages(body.session_id, limit=40, agent=body.agent),
    )

    frames: asyncio.Queue[str] = asyncio.Queue()

    async def publish(event_type: EventType, payload: dict) -> None:
        event = await bus.publish(event_type, body.session_id, payload, turn_id=turn_id)
        await frames.put(_format(event))

    async def stream() -> AsyncIterator[str]:
        await publish(EventType.TURN_STARTED, {})

        async def run() -> None:
            try:
                deltas = provider.astream(
                    plan.messages, reasoning_effort=plan.reasoning_effort
                )
                await run_turn(
                    plan=plan,
                    deltas=deltas,
                    memory=memory,
                    emit=publish,
                    question=body.text,
                    model=provider.model,
                    session_id=body.session_id,
                )
                await publish(EventType.TURN_ENDED, {})
            except Exception as exc:
                log.exception("turn %s failed", turn_id)
                await publish(EventType.ERROR, {"message": f"{type(exc).__name__}"})
            finally:
                await frames.put(None)

        task = asyncio.create_task(run())
        while True:
            frame = await frames.get()
            if frame is None:
                break
            yield frame
        await task

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/agents")
def list_agents() -> dict[str, list[str]]:
    """Which agents may answer a turn. Keys are agent names."""
    from hera.agents import load as load_agents

    return {"agents": sorted(load_agents())}
