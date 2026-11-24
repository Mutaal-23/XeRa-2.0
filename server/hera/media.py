"""Media artifacts: save tool output (frames, generated images) locally.

Artifacts live under ``HERA_DATA_DIR/<subdir>``, which is gitignored and stays
on the owner's machine. Nothing here leaves the device.
"""

from __future__ import annotations

import time
from pathlib import Path

from hera.settings import settings


def save_bytes(data: bytes, subdir: str, ext: str) -> str:
    """Write ``data`` to ``data/<subdir>/<unix-ms>.<ext>`` and return the path."""
    directory = Path(settings.data_dir) / subdir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{int(time.time() * 1000)}.{ext}"
    path.write_bytes(data)
    return str(path)
