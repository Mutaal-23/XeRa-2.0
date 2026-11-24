"""Image generation via Pollinations (free, no key).

The only network-bound tool. It is declared with the ``network`` permission and
requires approval, so it is never called silently. The fetch is injectable for
tests.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import quote

import httpx

from hera.settings import settings

Fetch = Callable[[str], bytes]


class GenerationError(RuntimeError):
    """Image generation failed."""


def _fetch(url: str) -> bytes:
    try:
        resp = httpx.get(url, follow_redirects=True, timeout=30.0)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise GenerationError(str(exc)) from exc
    return resp.content


def generate(prompt: str, *, fetch: Fetch = _fetch) -> bytes:
    """Return a generated image for ``prompt``."""
    url = f"{settings.pollinations_base}/{quote(prompt)}"
    return fetch(url)
