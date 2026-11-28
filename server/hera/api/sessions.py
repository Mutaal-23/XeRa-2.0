"""Session lifecycle."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from hera.behavior import director
from hera.events import EventType, UnknownSession, bus
from hera.sessions import Session
from hera.state import get_memory

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])
_CLIENT = re.compile(r"^[a-z0-9_-]{1,32}$")


def _last_key(client: str) -> str:
    if not _CLIENT.fullmatch(client):
        raise HTTPException(status_code=422, detail="invalid client")
    return f"last_session:{client}"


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
    get_memory().meta_set(_last_key(body.client), session.session_id)
    await bus.publish(
        EventType.SESSION_STARTED,
        session.session_id,
        {"client": session.client, "runtime": session.runtime},
    )
    return SessionResponse(**session.public())


@router.get("")
def list_sessions(limit: int = 60) -> dict[str, list[dict[str, object]]]:
    """Past conversations, most recent first, so the client can restore them."""
    return {"sessions": get_memory().sessions(limit=limit)}


@router.get("/last/{client}")
def last_session(client: str) -> dict[str, str | None]:
    return {"session_id": get_memory().meta_get(_last_key(client))}


@router.get("/{session_id}/history")
def session_history(session_id: str, limit: int = 400, client: str | None = None) -> dict[str, object]:
    """The stored transcript, and re-open the session so it can continue."""
    # A brand-new chat has no transcript yet; that is an empty history, not an
    # error. Opening the session also lets restored chats continue.
    memory = get_memory()
    messages = memory.conversation(session_id, limit=limit)
    bus.open_session(session_id)
    if client:
        memory.meta_set(_last_key(client), session_id)
    return {"session_id": session_id, "messages": messages}


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def close_session(session_id: str) -> None:
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="unknown session")
    try:
        await bus.publish(EventType.SESSION_ENDED, session_id)
    except UnknownSession:
        pass
    bus.close_session(session_id)
    director.forget(session_id)


@router.get("/{session_id}/exists")
def session_exists(session_id: str) -> dict[str, bool]:
    return {"exists": bus.has_session(session_id)}
