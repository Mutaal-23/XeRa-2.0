"""Event stream.

Server-Sent Events carry the timeline. Turn-scoped events must include
``turn_id`` so consumers can drop output from a cancelled turn.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from hera.events import Event, EventType, UnknownSession, bus
from hera.settings import settings

router = APIRouter(prefix="/api/v1/sessions", tags=["events"])

KEEPALIVE_SECONDS = 15.0


class PublishRequest(BaseModel):
    type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    turn_id: str | None = None


def _format(event: Event) -> str:
    return f"id: {event.seq}\nevent: {event.type.value}\ndata: {event.to_json()}\n\n"


@router.get("/{session_id}/events")
async def stream_events(session_id: str, request: Request) -> StreamingResponse:
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")

    queue = bus.subscribe(session_id)

    async def generator() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            last_header = request.headers.get("last-event-id")
            last_event_id = int(last_header) if last_header and last_header.isdigit() else None
            for event in bus.replay(session_id, last_event_id):
                yield _format(event)
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield _format(event)
        finally:
            bus.unsubscribe(session_id, queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{session_id}/events", status_code=status.HTTP_202_ACCEPTED)
async def publish_event(session_id: str, body: PublishRequest) -> dict[str, int]:
    """Publish a timeline event.

    Available in development for wiring clients and tests. In production only
    the runtime adapter may publish.
    """
    if not settings.is_dev:
        raise HTTPException(status_code=404, detail="not found")
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")
    try:
        event = await bus.publish(body.type, session_id, body.payload, body.turn_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except UnknownSession as exc:
        raise HTTPException(status_code=404, detail="unknown session") from exc
    return {"seq": event.seq}


@router.get("/{session_id}/events/schema")
def event_schema() -> dict[str, Any]:
    return {"types": [t.value for t in EventType]}


__all__ = ["json", "router"]
