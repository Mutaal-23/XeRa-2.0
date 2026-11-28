"""Local media artifacts and safe public URLs for generated images."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from hera.settings import settings


def images_directory() -> Path:
    return Path(settings.data_dir) / "images"


def save_bytes(data: bytes, subdir: str, ext: str) -> str:
    """Write a non-public artifact such as a camera capture."""
    directory = Path(settings.data_dir) / subdir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}.{ext}"
    path.write_bytes(data)
    return str(path)


def detect_image(data: bytes) -> tuple[str, str]:
    """Return ``(extension, media_type)`` for supported image bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif", "image/gif"
    raise ValueError("unsupported image format")


def save_image(data: bytes, *, subdir: str = "images") -> dict:
    """Save a generated image and return public, path-free metadata."""
    if not data:
        raise ValueError("empty image")
    ext, media_type = detect_image(data)
    directory = Path(settings.data_dir) / subdir
    directory.mkdir(parents=True, exist_ok=True)
    media_id = uuid.uuid4().hex
    path = directory / f"{media_id}.{ext}"
    path.write_bytes(data)
    return {
        "id": media_id,
        "url": f"/api/v1/media/{media_id}",
        "media_type": media_type,
        "bytes": len(data),
        "path": str(path),
    }
