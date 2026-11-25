"""Avatar endpoint: what she is wearing right now.

The client renders the returned model; it never chooses the outfit.
"""

from __future__ import annotations

from fastapi import APIRouter

from hera.state import get_memory
from hera.wardrobe import payload, sync

router = APIRouter(prefix="/api/v1", tags=["avatar"])


@router.get("/avatar")
def avatar() -> dict:
    key, _ = sync(get_memory())
    return payload(key)
