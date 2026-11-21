"""Health and capability reporting.

Reports what is configured without exposing secrets. A lane that is not
configured says so; it is never implied.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Response, status

from hera import __version__
from hera.settings import settings

router = APIRouter(tags=["system"])


def _capabilities() -> dict[str, object]:
    key_env = settings.llm_api_key_env
    return {
        "runtime": settings.runtime,
        "runtime_configured": settings.runtime != "none",
        "llm_configured": bool(settings.llm_base_url and settings.llm_model),
        "llm_model": settings.llm_model or None,
        "llm_key_present": bool(os.environ.get(key_env)),
        "voice": "not_configured",
        "avatar": "not_configured",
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
    """Ready means the service can accept a session.

    A missing runtime is not a readiness failure in Phase 0; it is reported.
    """
    caps = _capabilities()
    ok = True
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"ready": ok, "capabilities": caps}
