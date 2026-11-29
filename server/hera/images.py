"""Free image generation with a key-free Pollinations-first provider chain."""

from __future__ import annotations

import base64
import time
from collections.abc import Callable
from urllib.parse import quote

import httpx

from hera.settings import settings


class GenerationError(RuntimeError):
    """Image generation failed."""


def _fetch(url: str) -> bytes:
    try:
        resp = httpx.get(url, follow_redirects=True, timeout=30.0)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise GenerationError(f"Pollinations returned HTTP {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise GenerationError("Pollinations request failed") from exc
    return resp.content


def generate(prompt: str, *, fetch: Callable[[str], bytes] = _fetch) -> bytes:
    """Return a generated image from the legacy key-free Pollinations endpoint."""
    url = f"{settings.pollinations_base}/{quote(prompt)}"
    return fetch(url)


_HORDE_BASE = "https://stablehorde.net/api/v2"
_HORDE_HEADERS = {"apikey": "0000000000", "Client-Agent": "XeRa:2.0:personal-companion"}


def _horde_submit(
    prompt: str,
    *,
    source_image: str | None = None,
    denoising_strength: float | None = None,
) -> str:
    try:
        params = {"width": 512, "height": 512, "steps": 20 if source_image else 16, "n": 1}
        if source_image:
            params["denoising_strength"] = denoising_strength
        payload = {"prompt": prompt, "params": params}
        if source_image:
            payload["source_image"] = source_image
            payload["source_processing"] = "img2img"
        response = httpx.post(
            f"{_HORDE_BASE}/generate/async",
            headers=_HORDE_HEADERS,
            json=payload,
            timeout=30.0,
        )
        response.raise_for_status()
        job_id = response.json().get("id")
    except (httpx.HTTPError, ValueError) as exc:
        raise GenerationError("AI Horde submission failed") from exc
    if not isinstance(job_id, str) or not job_id:
        raise GenerationError("AI Horde returned no job id")
    return job_id


def _horde_status(job_id: str) -> dict:
    try:
        response = httpx.get(
            f"{_HORDE_BASE}/generate/status/{job_id}",
            headers=_HORDE_HEADERS,
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            return {}
        raise GenerationError("AI Horde status request failed") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise GenerationError("AI Horde status request failed") from exc


def generate_horde(
    prompt: str,
    *,
    submit: Callable[[str], str] = _horde_submit,
    status: Callable[[str], dict] = _horde_status,
    fetch: Callable[[str], bytes] = _fetch,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = 120.0,
    source_image: bytes | None = None,
    denoising_strength: float = 0.55,
) -> bytes:
    """Generate through AI Horde, optionally conditioned on a source image."""
    if source_image is not None:
        if not source_image:
            raise GenerationError("empty source image")
        encoded = base64.b64encode(source_image).decode("ascii")
        job_id = submit(prompt, source_image=encoded, denoising_strength=denoising_strength)
    else:
        job_id = submit(prompt)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = status(job_id)
        if data.get("faulted"):
            raise GenerationError("AI Horde worker failed")
        if data.get("done"):
            generations = data.get("generations") or []
            if not generations:
                raise GenerationError("AI Horde returned no image")
            image = generations[0].get("img", "")
            if isinstance(image, str) and image.startswith(("http://", "https://")):
                return fetch(image)
            try:
                return base64.b64decode(image)
            except (ValueError, TypeError) as exc:
                raise GenerationError("AI Horde returned invalid image data") from exc
        sleep(min(3.0, max(0.0, deadline - time.monotonic())))
    # A worker can finish during the final sleep; check once before giving up.
    data = status(job_id)
    if data.get("done"):
        generations = data.get("generations") or []
        if generations:
            image = generations[0].get("img", "")
            if isinstance(image, str) and image.startswith(("http://", "https://")):
                return fetch(image)
            try:
                return base64.b64decode(image)
            except (ValueError, TypeError) as exc:
                raise GenerationError("AI Horde returned invalid image data") from exc
    raise GenerationError("AI Horde timed out")


def generate_with_fallback(prompt: str) -> bytes:
    """Try Pollinations, then the anonymous AI Horde queue when exhausted."""
    try:
        return generate(prompt)
    except GenerationError as primary:
        try:
            return generate_horde(prompt, timeout=settings.image_fallback_timeout)
        except GenerationError as fallback:
            raise GenerationError(f"image providers unavailable ({primary}; {fallback})") from fallback
