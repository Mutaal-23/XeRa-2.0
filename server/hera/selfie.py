"""Hera-specific generated portraits, separate from her authoritative VRM."""

from __future__ import annotations

import re
from pathlib import Path

from hera.images import GenerationError, generate, generate_horde, generate_with_fallback
from hera.settings import settings

HERA_IDENTITY = (
    "Hera, the female AI companion from XeRa, a friendly expressive young-adult woman "
    "with a heart-shaped face, fair skin, bright blue eyes, a small straight nose, "
    "soft smile and chin-length blonde bob hair, in a polished semi-realistic "
    "3D/anime portrait style"
)
EXTRA_OUTFITS = {"green-dress": "green dress"}


def reference_image() -> Path | None:
    """Locate the owner's canonical Hera face reference across install layouts."""
    root = Path(__file__).resolve().parents[2]
    candidates = (
        Path(settings.data_dir) / "avatar" / "hera-reference.png",
        root / "data" / "avatar" / "hera-reference.png",
        root / "server" / "data" / "avatar" / "hera-reference.png",
    )
    return next((path for path in candidates if path.is_file()), None)


def generate_portrait(prompt: str) -> bytes:
    """Use img2img identity conditioning whenever a canonical reference exists."""
    reference = reference_image()
    if reference is None:
        return generate_with_fallback(prompt)
    conditioned = (
        f"{prompt} Use the source image as the exact identity reference. "
        "Preserve Hera's face shape, blonde hair, eye shape and skin tone; "
        "change only the outfit, pose, scene and rendering style."
    )
    try:
        return generate_horde(
            conditioned,
            source_image=reference.read_bytes(),
            denoising_strength=0.55,
            timeout=settings.image_fallback_timeout,
        )
    except GenerationError:
        # The anonymous img2img queue can be busy. A detailed identity prompt is
        # better than no image, while the reference-conditioned path remains first.
        return generate(conditioned)


def normalize(value: str, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(value).strip())[:limit]


def build_prompt(
    outfit: str,
    *,
    pose: str = "relaxed natural pose",
    scene: str = "soft cinematic light and a simple flattering background",
) -> str:
    """Build a consistent, non-sexual portrait prompt."""
    outfit = normalize(outfit, 80) or "her current outfit"
    pose = normalize(pose, 120) or "relaxed natural pose"
    scene = normalize(scene, 160) or "soft cinematic light and a simple background"
    return (
        f"Portrait of {HERA_IDENTITY}. She is wearing {outfit}, {pose}, {scene}. "
        "Preserve her established companion identity; do not copy a real person's likeness. "
        "Fully clothed, tasteful, non-sexual, no text, no watermark, no logo."
    )
