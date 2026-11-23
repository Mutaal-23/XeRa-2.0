"""Vision: ask the Lens lane to describe an image.

The one path where raw pixels leave the device. It is explicit, per-request and
never run in the background. The lane is provider-agnostic — the model is
whatever ``lens`` resolves to in ``hera.lanes``.
"""

from __future__ import annotations

from hera.llm import Message, OpenAICompatible, image_content

VISION_SYSTEM = (
    "You describe images accurately and concisely. "
    "Report only what you can see; do not invent or editorialise."
)


def describe_image(
    image_bytes: bytes,
    prompt: str,
    provider: OpenAICompatible,
) -> str:
    """Send one image to a vision lane and return its description."""
    messages = [
        Message("system", VISION_SYSTEM),
        Message("user", image_content(prompt, image_bytes)),
    ]
    result = provider.complete(messages)
    return result.content
