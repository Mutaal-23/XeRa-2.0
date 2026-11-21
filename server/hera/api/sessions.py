"""Session lifecycle."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from hera.events import EventType, UnknownSession, bus
from hera.sessions import Session

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


class CreateSessionRequest(BaseModel):
    client: str = Field(default="unknown", max_length=64)
    runtime: str = Field(default="none", max_length=64)


class SessionResponse(BaseModel):
    session_id: str
    created_at: str
    client: str
    runtime: str


@router.post("", status_code=status.HTTP_201_CREATED, response_model=SessionResponse)
async def create_session(body: CreateSessionRequest | None = None) -> SessionResponse:
    body = body or CreateSessionRequest()
    session = Session.create(client=body.client, runtime=body.runtime)
    bus.open_session(session.session_id)
    await bus.publish(
        EventType.SESSION_STARTED,
        session.session_id,
        {"client": session.client, "runtime": session.runtime},
    )
    return SessionResponse(**session.public())


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def close_session(session_id: str) -> None:
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")
    try:
        await bus.publish(EventType.SESSION_ENDED, session_id)
    except UnknownSession:
        pass
    bus.close_session(session_id)


@router.get("/{session_id}/exists")
def session_exists(session_id: str) -> dict[str, bool]:
    return {"exists": bus.has_session(session_id)}
