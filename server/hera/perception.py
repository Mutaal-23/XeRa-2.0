"""Perception: local screen capture and OCR.

Screen text never leaves the device. ``grim`` (Wayland) captures a frame and
``tesseract`` reads it; both run locally, so this respects the local-first rule
(D-011). Vision-model understanding of a frame is a separate, later path — this
module is text only.

The shell work is behind injectable runners so every path is testable without a
display, without root, and without tesseract installed.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable

from hera.settings import settings

Capture = Callable[[str | None], bytes]
Ocr = Callable[[bytes, str], str]


class CaptureError(RuntimeError):
    """Screen capture or OCR failed (missing tool, no display, bad region)."""


def _grim_png(region: str | None) -> bytes:
    """Capture a PNG frame. ``region`` is grim geometry, e.g. ``0,0 800x600``."""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        cmd = ["grim"]
        if region:
            cmd += ["-g", region]
        cmd.append(path)
        try:
            subprocess.run(
                cmd, capture_output=True, check=True, timeout=settings.capture_timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("screen capture timed out") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise CaptureError(str(exc)) from exc
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)


def _tesseract(png: bytes, lang: str) -> str:
    """OCR a PNG frame to text."""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        with open(path, "wb") as fh:
            fh.write(png)
        try:
            out = subprocess.run(
                ["tesseract", path, "stdout", "-l", lang],
                capture_output=True,
                check=True,
                timeout=settings.capture_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("OCR timed out") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise CaptureError(str(exc)) from exc
        return out.stdout.decode("utf-8", errors="replace").strip()
    finally:
        os.unlink(path)


def capture_png(region: str | None = None, *, runner: Capture = _grim_png) -> bytes:
    return runner(region)


def ocr_text(png: bytes, *, lang: str | None = None, runner: Ocr = _tesseract) -> str:
    return runner(png, lang or settings.ocr_lang)


def read_screen(
    region: str | None = None,
    *,
    lang: str | None = None,
    capture: Capture = _grim_png,
    ocr: Ocr = _tesseract,
) -> str:
    """Capture the screen and return its text."""
    return ocr(capture(region), lang or settings.ocr_lang)
