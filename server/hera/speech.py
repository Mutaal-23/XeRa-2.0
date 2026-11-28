"""Audible voice: local text-to-speech.

Runs on-device through Piper (ONNX). Audio never leaves the machine and no paid
service is involved. The shell work is behind an injectable runner so every path
is testable without a voice model.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from collections.abc import Callable
from pathlib import Path

from hera.settings import settings

__all__ = ["SpeechUnavailable", "spoken_text", "synthesize", "warm"]

_STAGE_LINE = re.compile(r"^\s*(?:\([^()\n]{1,160}\)|\*[^*\n]{1,160}\*)\s*$")
_INLINE_STAGE = re.compile(r"(?<!\w)\*[^*\n]{1,160}\*(?!\w)")
_LEADING_STAGE = re.compile(r"^\s*\([^()\n]{1,160}\)\s*")


def spoken_text(text: str) -> str:
    """Remove presentation-only stage directions before Piper sees the text."""
    kept = [line for line in text.splitlines() if not _STAGE_LINE.match(line)]
    body = _INLINE_STAGE.sub("", "\n".join(kept))
    body = _LEADING_STAGE.sub("", body)
    return " ".join(body.split()).strip()

Runner = Callable[[str, str], bytes]


class SpeechUnavailable(RuntimeError):
    """TTS is not configured or failed."""


def _piper_bin() -> str:
    """Locate the piper executable, including a venv that is not on PATH."""
    if settings.tts_command:
        return settings.tts_command
    found = shutil.which("piper")
    if found:
        return found
    sibling = Path(sys.executable).parent / "piper"
    return str(sibling) if sibling.exists() else "piper"


def _piper(text: str, voice: str) -> bytes:
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        proc = subprocess.run(
            [_piper_bin(), "--model", voice, "--output_file", path],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=settings.tts_timeout,
            check=False,
        )
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", "ignore").strip()[:200]
            raise SpeechUnavailable(detail or "piper failed")
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError as exc:
        raise SpeechUnavailable("piper is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise SpeechUnavailable("tts timed out") from exc
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# One loaded voice per model path. Loading the ONNX graph costs ~1.5s, which is
# most of a sentence's audio; keeping it warm makes streamed speech start on the
# first sentence instead of after the whole reply.
_voices: dict[str, object] = {}
_voice_lock = threading.Lock()


def _piper_fast(text: str, voice: str) -> bytes:
    """Render through Piper's Python API with a cached voice."""
    with _voice_lock:
        loaded = _voices.get(voice)
        if loaded is None:
            from piper.voice import PiperVoice

            loaded = PiperVoice.load(voice)
            _voices[voice] = loaded
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            loaded.synthesize_wav(text, handle)  # type: ignore[attr-defined]
        return buffer.getvalue()


def _render(text: str, voice: str) -> bytes:
    """Prefer the in-process engine; fall back to the CLI if it is missing."""
    try:
        return _piper_fast(text, voice)
    except Exception:  # noqa: BLE001 - the CLI is the safety net
        return _piper(text, voice)


def synthesize(text: str, *, voice: str | None = None, runner: Runner = _render) -> bytes:
    """Render ``text`` to WAV bytes with the configured voice."""
    body = spoken_text(text)
    if not body:
        raise SpeechUnavailable("empty text")
    voice = voice or settings.tts_voice
    if not voice:
        raise SpeechUnavailable("no voice model configured")
    return runner(body, voice)


def warm() -> bool:
    """Load the voice model ahead of the first sentence. Never raises."""
    voice = settings.tts_voice
    if not voice:
        return False
    try:
        _piper_fast("Mm.", voice)
        return True
    except Exception:  # noqa: BLE001 - warmup is best effort
        return False
