"""Serve only recorded generated images from the allowlisted directory."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from hera.media import images_directory
from hera.state import get_memory

router = APIRouter(prefix="/api/v1/media", tags=["media"])
_MEDIA_ID = re.compile(r"^[a-f0-9]{32}$")


@router.get("")
def list_media(limit: int = 20, agent: str | None = None) -> dict:
    limit = max(1, min(limit, 100))
    return {"media": get_memory().media_list(limit=limit, agent=agent)}


@router.get("/{media_id}")
def serve_media(media_id: str) -> FileResponse:
    if not _MEDIA_ID.fullmatch(media_id):
        raise HTTPException(status_code=404, detail="unknown media")
    row = get_memory().media_get(media_id)
    if row is None:
        raise HTTPException(status_code=404, detail="unknown media")
    path = Path(row["path"]).resolve()
    root = images_directory().resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="unknown media") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="media file missing")
    return FileResponse(
        path,
        media_type=row["mime_type"],
        headers={"Cache-Control": "private, max-age=86400"},
    )
