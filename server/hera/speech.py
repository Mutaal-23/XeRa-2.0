"""Audible voice: local text-to-speech.

Runs on-device through Piper (ONNX). Audio never leaves the machine and no paid
service is involved. The shell work is behind an injectable runner so every path
is testable without a voice model.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable

from hera.settings import settings

__all__ = ["SpeechUnavailable", "synthesize"]

Runner = Callable[[str, str], bytes]


class SpeechUnavailable(RuntimeError):
    """TTS is not configured or failed."""


def _piper(text: str, voice: str) -> bytes:
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        proc = subprocess.run(
            ["piper", "--model", voice, "--output_file", path],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=settings.tts_timeout,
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


def synthesize(text: str, *, voice: str | None = None, runner: Runner = _piper) -> bytes:
    """Render ``text`` to WAV bytes with the configured voice."""
    body = text.strip()
    if not body:
        raise SpeechUnavailable("empty text")
    voice = voice or settings.tts_voice
    if not voice:
        raise SpeechUnavailable("no voice model configured")
    return runner(body, voice)
