"""Small affect detector for avatar expression and mood persistence."""

from __future__ import annotations

import re

_POSITIVE = ("happy", "glad", "love", "great", "excited", "playful", "funny", "proud")
_TENDER = ("gentle", "soft", "care", "hug", "comfort", "safe", "tender", "miss you")
_SAD = ("sad", "sorry", "rough", "hard day", "lonely", "tired", "down", "hurt")
_ANGRY = ("angry", "annoyed", "frustrated", "unfair", "hate", "fed up")
_CURIOUS = ("curious", "wonder", "why", "how", "interesting", "explore")


def detect(text: str) -> str:
    low = text.lower()
    for emotion, words in (
        ("happy", _POSITIVE),
        ("tender", _TENDER),
        ("sad", _SAD),
        ("angry", _ANGRY),
        ("curious", _CURIOUS),
    ):
        if any(re.search(rf"\b{re.escape(word)}\b", low) for word in words):
            return emotion
    return "calm"
