"""Perception endpoint: read the screen as text.

Local only — the frame and the OCR stay on this machine. The endpoint returns
the text synchronously and, when a ``session_id`` is given, publishes a
``perception.captured`` event so the timeline stays the single source of truth.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from hera.events import EventType, bus
from hera.perception import CaptureError, read_screen

log = logging.getLogger("hera.perception")

router = APIRouter(prefix="/api/v1/perception", tags=["perception"])


class ScreenRead(BaseModel):
    region: str | None = None
    session_id: str | None = Field(default=None, min_length=1)


@router.post("/screen")
async def read_screen_endpoint(body: ScreenRead) -> dict:
    try:
        text = read_screen(region=body.region)
    except CaptureError as exc:
        raise HTTPException(status_code=502, detail="capture failed") from exc

    if body.session_id and bus.has_session(body.session_id):
        await bus.publish(
            EventType.PERCEPTION_CAPTURED,
            body.session_id,
            {"kind": "screen", "chars": len(text)},
        )
    return {"text": text, "chars": len(text)}
