"""Piper voice catalogue for Hera and Xeno."""

from __future__ import annotations

from pathlib import Path

import yaml

from hera.settings import settings

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _config_path() -> Path:
    if settings.voices_config:
        return Path(settings.voices_config).expanduser()
    return _PROJECT_ROOT / "config" / "voices.yaml"


def _resolve_voice_path(configured: str) -> Path:
    path = Path(configured).expanduser()
    if path.is_absolute():
        return path
    primary = _PROJECT_ROOT / path
    if primary.is_file() or path.parts[:3] != ("server", "data", "voices"):
        return primary
    # Installed packages keep voices at <root>/data/voices, while source and
    # VM deployments use <root>/server/data/voices.
    return _PROJECT_ROOT / "data" / "voices" / path.name


def voices() -> list[dict]:
    try:
        data = yaml.safe_load(_config_path().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return []
    rows = data.get("voices", []) if isinstance(data, dict) else []
    out: list[dict] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        path = _resolve_voice_path(str(row.get("path", "")))
        out.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name", row["id"])),
                "agent": str(row.get("agent", "hera")),
                "path": str(path),
                "available": path.is_file(),
            }
        )
    return out


def default_voice(agent: str) -> str:
    if agent == "xeno" and settings.xeno_tts_voice:
        return settings.xeno_tts_voice
    return settings.tts_voice
