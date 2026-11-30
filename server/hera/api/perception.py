"""Perception endpoints: read the screen as text, or describe an image.

- ``/screen`` is local OCR — the frame and text never leave the device.
- ``/describe`` is vision — it sends one image to the Lens lane. That is the
  single path where raw pixels leave the device, so it is explicit and
  per-request, never run in the background.
"""

from __future__ import annotations

import asyncio
import base64
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from hera.events import EventType, bus
from hera.lanes import build as build_lane
from hera.llm import ProviderError
from hera.perception import CaptureError, capture_png, read_screen
from hera.settings import settings
from hera.vision import describe_image

log = logging.getLogger("hera.perception")

router = APIRouter(prefix="/api/v1/perception", tags=["perception"])


class ScreenRead(BaseModel):
    region: str | None = None
    session_id: str | None = Field(default=None, min_length=1)


class Describe(BaseModel):
    image_b64: str | None = None
    region: str | None = None
    prompt: str = "What is in this image?"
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


def _max_image_bytes() -> int:
    return max(1, settings.vision_max_image_bytes)


def _decode_b64(value: str) -> bytes:
    raw = value.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    max_bytes = _max_image_bytes()
    # Reject an oversized payload before allocating the decoded copy.
    if len(raw) > (max_bytes * 4 // 3) + 4:
        raise HTTPException(status_code=413, detail="image too large")
    try:
        decoded = base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="invalid base64 image") from exc
    if len(decoded) > max_bytes:
        raise HTTPException(status_code=413, detail="image too large")
    return decoded


def _lens():
    try:
        return build_lane("lens")
    except (RuntimeError, KeyError) as exc:
        raise HTTPException(
            status_code=503, detail="vision lane not configured"
        ) from exc


@router.post("/describe")
async def describe_endpoint(body: Describe) -> dict:
    if (body.image_b64 is None) == (body.region is None):
        raise HTTPException(
            status_code=422, detail="provide exactly one of image_b64 or region"
        )

    if body.region is not None:
        try:
            image = capture_png(region=body.region)
        except CaptureError as exc:
            raise HTTPException(status_code=502, detail="capture failed") from exc
    else:
        image = _decode_b64(body.image_b64 or "")

    if len(image) > _max_image_bytes():
        raise HTTPException(status_code=413, detail="image too large")

    try:
        text = await asyncio.to_thread(describe_image, image, body.prompt, _lens())
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail="vision lane failed") from exc

    if body.session_id and bus.has_session(body.session_id):
        await bus.publish(
            EventType.PERCEPTION_CAPTURED,
            body.session_id,
            {"kind": "vision", "chars": len(text)},
        )
    return {"text": text}
