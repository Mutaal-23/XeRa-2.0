"""Voice input: local speech-to-text.

Runs on-device through faster-whisper (CTranslate2, CPU). Audio never leaves
the machine and no paid service is involved. The model loads lazily on first
use and is warmed at boot so the first push-to-talk is not slow.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

from hera.settings import settings

__all__ = ["AsrUnavailable", "available", "transcribe", "warm"]


class AsrUnavailable(RuntimeError):
    """Speech-to-text is not installed or failed."""


_model: object | None = None
_model_lock = threading.Lock()
_load_error: str | None = None


def _import_faster_whisper() -> object | None:
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # noqa: BLE001 - a missing optional dep is not fatal
        return None
    return faster_whisper


def available() -> bool:
    """True when the ASR engine is installed and a model can be loaded."""
    return _import_faster_whisper() is not None


def _load() -> object:
    global _model, _load_error
    with _model_lock:
        if _model is not None:
            return _model
        module = _import_faster_whisper()
        if module is None:
            raise AsrUnavailable("faster-whisper is not installed")
        try:
            _model = module.WhisperModel(  # type: ignore[attr-defined]
                settings.asr_model,
                device="cpu",
                compute_type="int8",
                download_root=settings.asr_cache_dir or None,
            )
            _load_error = None
        except Exception as exc:  # noqa: BLE001 - download/CPU errors are reported
            _load_error = str(exc)[:200]
            raise AsrUnavailable(f"could not load {settings.asr_model}: {_load_error}") from exc
        return _model


def warm() -> bool:
    """Load the model ahead of time. Never raises."""
    try:
        _load()
        return True
    except AsrUnavailable:
        return False


def transcribe(path: Path) -> str:
    """Return the spoken text in ``path`` (16 kHz mono WAV)."""
    model = _load()
    audio = _decode(path)
    try:
        segments, _info = model.transcribe(  # type: ignore[attr-defined]
            audio if audio is not None else str(path),
            beam_size=1,
            language=settings.asr_language or None,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:  # noqa: BLE001 - report, never crash the server
        raise AsrUnavailable(f"transcription failed: {str(exc)[:160]}") from exc
    return " ".join(text.split())


def _decode(path: Path) -> object | None:
    """Decode to a float32 mono array without touching ``av``.

    faster-whisper's bundled decoder depends on a specific PyAV API, and PyAV
    has moved on; feeding it samples is both safer and faster. WAV is read
    directly, anything else is converted with ffmpeg. ``None`` means "let the
    engine open the file itself".
    """
    try:
        import numpy as np
        import wave

        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            frames = handle.readframes(handle.getnframes())
        if width == 2 and channels == 1 and rate == 16_000:
            return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:  # noqa: BLE001 - not a plain WAV; try ffmpeg below
        pass

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "quiet",
                "-i",
                str(path),
                "-f",
                "s16le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-",
            ],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        import numpy as np

        return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:  # noqa: BLE001 - fall back to the engine's own decoder
        return None
