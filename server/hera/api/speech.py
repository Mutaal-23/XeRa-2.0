"""Speech endpoints: local text-to-speech and local speech-to-text."""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from hera import asr
from hera.recorder import RecordingError, live, recorder
from hera.settings import settings
from hera.speech import SpeechUnavailable, synthesize

router = APIRouter(prefix="/api/v1/speech", tags=["speech"])
_SAFE_SUFFIX = re.compile(r"^\.[A-Za-z0-9]{1,8}$")


class Speak(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None


class Listened(BaseModel):
    text: str


@router.get("/voices")
async def list_voices() -> dict[str, object]:
    from hera.voices import voices

    return {"voices": voices()}


@router.post("/synthesize")
async def synthesize_endpoint(body: Speak) -> Response:
    if len(body.text) > settings.tts_max_chars:
        raise HTTPException(
            status_code=413,
            detail=f"text exceeds {settings.tts_max_chars} characters",
        )
    voice = body.voice
    if voice:
        from hera.voices import voices

        matched = next((v["path"] for v in voices() if v["id"] == voice), None)
        if matched is None:
            raise HTTPException(status_code=422, detail="unknown voice id")
        voice = matched
    try:
        audio = await asyncio.to_thread(synthesize, body.text, voice=voice)
    except SpeechUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=audio, media_type="audio/wav")


@router.get("/status")
async def status() -> dict[str, object]:
    return {
        "asr": "ready" if asr.available() else "unavailable",
        "model": settings.asr_model,
        "recording": recorder.recording,
        "tts": "ready" if settings.tts_voice else "unavailable",
    }


@router.post("/listen/start")
async def listen_start() -> dict[str, object]:
    if not asr.available():
        raise HTTPException(status_code=503, detail="speech recognition is not installed")
    try:
        recorder.start()
    except RecordingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"recording": True}


@router.post("/listen/stop")
async def listen_stop() -> Listened:
    try:
        path = recorder.stop()
    except RecordingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    try:
        text = await asyncio.to_thread(asr.transcribe, path)
    except asr.AsrUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

    return Listened(text=text)


@router.post("/live/start")
async def live_start() -> dict[str, object]:
    if not asr.available():
        raise HTTPException(status_code=503, detail="speech recognition is not installed")
    try:
        live.start()
    except RecordingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"live": True}


@router.post("/live/stop")
async def live_stop() -> dict[str, object]:
    live.stop()
    return {"live": False}


class MuteBody(BaseModel):
    muted: bool


@router.post("/live/mute")
async def live_mute(body: MuteBody) -> dict[str, object]:
    """Drop microphone audio without closing the stream (used while she speaks)."""
    live.set_muted(body.muted)
    return {"muted": body.muted}


@router.get("/live/events")
async def live_events() -> StreamingResponse:
    """Server-sent utterances, one per finished sentence spoken by the owner."""

    async def emit() -> AsyncIterator[str]:
        idle = 0.0
        while True:
            item = await asyncio.to_thread(live.next_event, 0.5)
            if item is None:
                if not live.running:
                    break
                idle += 0.5
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                continue
            idle = 0.0
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        emit(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/listen/cancel")
async def listen_cancel() -> dict[str, object]:
    recorder.cancel()
    return {"recording": False}


@router.post("/transcribe")
async def transcribe_endpoint(request: Request) -> Listened:
    """Accept a raw audio body from any client that does have a microphone.

    The body is the file itself (``audio/wav``, ``audio/webm``, ...); the
    optional ``X-Filename`` header only supplies the extension for decoding.
    """
    max_bytes = settings.transcribe_max_bytes
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise HTTPException(status_code=413, detail="audio too large")

    data = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        data.extend(chunk)
        if len(data) > max_bytes:
            raise HTTPException(status_code=413, detail="audio too large")
    if not data:
        raise HTTPException(status_code=400, detail="empty audio")

    extension = Path(request.headers.get("x-filename", "clip.wav")).suffix
    if not _SAFE_SUFFIX.fullmatch(extension):
        extension = ".wav"
    fd, name = tempfile.mkstemp(suffix=extension)
    os.close(fd)
    try:
        await asyncio.to_thread(_write, name, bytes(data))
        text = await asyncio.to_thread(asr.transcribe, Path(name))
    except asr.AsrUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass
    return Listened(text=text)


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
