"""Hera-specific generated portraits, separate from her authoritative VRM."""

from __future__ import annotations

import re

HERA_IDENTITY = (
    "Hera, the female AI companion from XeRa, a friendly expressive young-adult woman "
    "with a polished semi-realistic 3D/anime portrait style, warm eyes and a subtle natural smile"
)
EXTRA_OUTFITS = {"green-dress": "green dress"}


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
