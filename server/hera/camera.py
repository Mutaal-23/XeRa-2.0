"""Camera: capture a single frame from a local video device.

Local only — the frame stays on this machine until a caller explicitly sends it
elsewhere. ``ffmpeg`` pulls one PNG frame from ``/dev/video*``. The shell work
is behind an injectable runner so it is testable without a camera.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from hera.settings import settings

Runner = Callable[[list[str]], bytes]


class CaptureError(RuntimeError):
    """Camera capture failed (missing device, no ffmpeg, permission)."""


def _ffmpeg_frame(cmd: list[str]) -> bytes:
    try:
        proc = subprocess.run(
            cmd, capture_output=True, check=True, timeout=settings.capture_timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise CaptureError("camera capture timed out") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise CaptureError(str(exc)) from exc
    return proc.stdout


def capture_frame(device: str | None = None, *, runner: Runner = _ffmpeg_frame) -> bytes:
    """Return one PNG frame from the camera device."""
    device = device or settings.camera_device
    cmd = [
        "ffmpeg",
        "-loglevel", "error",
        "-f", "v4l2",
        "-i", device,
        "-frames:v", "1",
        "-f", "image2pipe",
        "-vcodec", "png",
        "-",
    ]
    return runner(cmd)
