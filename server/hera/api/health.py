"""Health and capability reporting based on the actual configured runtime."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Response, status

from hera import __version__
from hera.settings import settings

router = APIRouter(tags=["system"])


def _asr_installed() -> bool:
    try:
        from hera.asr import available

        return available()
    except Exception:  # noqa: BLE001 - reporting must never raise
        return False


def _recorder_installed() -> bool:
    return any(shutil.which(name) for name in ("pw-record", "parecord", "arecord"))


def _tts_installed() -> bool:
    return bool(settings.tts_voice and Path(settings.tts_voice).expanduser().is_file())


def _avatar_installed() -> bool:
    root = Path(__file__).resolve().parents[3]
    candidates = (
        root / "app" / "dist" / "models" / "hera" / "blue-dress.vrm",
        root / "app" / "public" / "models" / "hera" / "blue-dress.vrm",
    )
    return any(path.is_file() for path in candidates)


def _capabilities() -> dict[str, object]:
    from hera.lanes import configured

    lanes = configured()
    brain = lanes.get("hera-brain")
    voice = lanes.get("hera")
    return {
        "runtime": settings.runtime,
        "runtime_configured": settings.runtime != "none",
        "llm_configured": brain is not None,
        "llm_model": brain.model if brain else None,
        "brain_fallback_model": brain.fallback.model if brain and brain.fallback else None,
        "llm_key_present": bool(settings.intelligence_key.get_secret_value() or settings.gemini_key),
        "brain_ready": brain is not None,
        "voice": "configured" if voice else "not_configured",
        "voice_model": voice.model if voice else None,
        "lens_shared": bool(settings.lens_base_url),
        "asr": "configured" if _asr_installed() else "not_configured",
        "asr_model": settings.asr_model,
        "recorder": "configured" if _recorder_installed() else "not_configured",
        "tts": "configured" if _tts_installed() else "not_configured",
        "avatar": "configured" if _avatar_installed() else "not_configured",
    }


@router.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "hera-server",
        "version": __version__,
        "env": settings.env,
        "capabilities": _capabilities(),
    }


@router.get("/ready")
def ready(response: Response) -> dict[str, object]:
    """Ready means at least one Hera conversation lane can accept a turn."""
    caps = _capabilities()
    ok = bool(caps["brain_ready"] or caps["voice"] == "configured")
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"ready": ok, "capabilities": caps}
