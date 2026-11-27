"""Health and capability reporting.

Reports what is configured without exposing secrets. A lane that is not
configured says so; it is never implied.
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from hera import __version__
from hera.settings import settings

router = APIRouter(tags=["system"])


def _capabilities() -> dict[str, object]:
    voice_ready = bool(
        settings.nanogpt_base_url
        and settings.voice_model
        and settings.nanogpt_api_key.get_secret_value()
    )
    brain_ready = settings.llm_configured and settings.llm_key_present
    from hera.lanes import configured

    brain = configured().get("hera-brain")
    brain_model = brain.model if brain else (settings.llm_model or None)
    brain_fallback = brain.fallback.model if brain and brain.fallback else None
    return {
        "runtime": settings.runtime,
        "runtime_configured": settings.runtime != "none",
        "llm_configured": brain_ready,
        "llm_model": brain_model,
        "brain_fallback_model": brain_fallback,
        "llm_key_present": settings.llm_key_present,
        "brain_ready": brain_ready,
        "voice": "configured" if voice_ready else "not_configured",
        "voice_model": settings.voice_model or None,
        "lens_shared": bool(settings.lens_base_url),
        "asr": "configured" if _asr_installed() else "not_configured",
        "asr_model": settings.asr_model,
        "avatar": "not_configured",
    }


def _asr_installed() -> bool:
    try:
        from hera.asr import available

        return available()
    except Exception:  # noqa: BLE001 - reporting must never raise
        return False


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
    """Ready means the service can accept a session.

    A missing runtime is not a readiness failure in Phase 0; it is reported.
    """
    caps = _capabilities()
    ok = True
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"ready": ok, "capabilities": caps}
