"""Health and capability reporting based on the actual configured runtime."""

from __future__ import annotations

import shutil
from pathlib import Path

import httpx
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


def _lane_usable(lane) -> bool:
    """A lane can accept a turn only with a base URL, model and a key."""
    return bool(lane is not None and lane.base_url and lane.model and lane.api_key)


def _database_ok() -> bool:
    """True when the shared store can answer a trivial query."""
    try:
        from hera.state import get_memory

        get_memory().conn.execute("SELECT 1").fetchone()
        return True
    except Exception:  # noqa: BLE001 - readiness must never raise
        return False


def _upstream_ok() -> bool:
    """Readiness probe for Shared VM mode; auth/status is public and secret-free."""
    if not settings.upstream_configured:
        return True
    url = f"{settings.safe_upstream_url.rstrip('/')}/api/v1/auth/status"
    try:
        response = httpx.get(url, timeout=min(3.0, settings.upstream_timeout))
        return response.status_code == 200
    except httpx.HTTPError:
        return False


def _capabilities() -> dict[str, object]:
    from hera.lanes import configured

    lanes = configured()
    brain = lanes.get("hera-brain")
    voice = lanes.get("hera")
    return {
        "runtime": settings.runtime,
        "runtime_configured": settings.runtime != "none",
        "llm_configured": _lane_usable(brain),
        "llm_model": brain.model if _lane_usable(brain) else None,
        "brain_fallback_model": brain.fallback.model if brain and brain.fallback else None,
        "llm_key_present": bool(settings.intelligence_key.get_secret_value() or settings.gemini_key),
        "brain_ready": _lane_usable(brain),
        "voice": "configured" if _lane_usable(voice) else "not_configured",
        "voice_model": voice.model if _lane_usable(voice) else None,
        "lens_shared": bool(settings.lens_base_url),
        "asr": "configured" if _asr_installed() else "not_configured",
        "asr_model": settings.asr_model,
        "recorder": "configured" if _recorder_installed() else "not_configured",
        "tts": "configured" if _tts_installed() else "not_configured",
        "avatar": "configured" if _avatar_installed() else "not_configured",
        "upstream_configured": settings.upstream_configured,
        "upstream_url": settings.safe_upstream_url or None,
    }


@router.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "hera-server",
        "version": __version__,
        "env": settings.env,
        "database": "ok" if _database_ok() else "unavailable",
        "capabilities": _capabilities(),
    }


@router.get("/ready")
def ready(response: Response) -> dict[str, object]:
    """Ready means a usable conversation lane and a reachable database.

    In Shared VM mode the conversation lane lives on the VM, so only the local
    SQLite store is still required here.
    """
    caps = _capabilities()
    if caps.get("upstream_configured"):
        lane_ok = True
    else:
        lane_ok = bool(caps["brain_ready"] or caps["voice"] == "configured")
    database_ok = _database_ok()
    upstream_ok = _upstream_ok()
    ok = lane_ok and database_ok and upstream_ok
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "ready": ok,
        "database": "ok" if database_ok else "unavailable",
        "upstream": "ok" if upstream_ok else "unavailable",
        "capabilities": caps,
    }
