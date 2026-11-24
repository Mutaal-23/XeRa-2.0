"""Speech endpoint: render text to audio locally."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from hera.speech import SpeechUnavailable, synthesize

router = APIRouter(prefix="/api/v1/speech", tags=["speech"])


class Speak(BaseModel):
    text: str = Field(min_length=1)


@router.post("/synthesize")
async def synthesize_endpoint(body: Speak) -> Response:
    try:
        audio = await asyncio.to_thread(synthesize, body.text)
    except SpeechUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=audio, media_type="audio/wav")
