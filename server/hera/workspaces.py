"""Owner-defined workspace presets with exact, shell-free launches."""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "workspaces.yaml"
_SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_SAFE_DESKTOP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")


class WorkspaceError(RuntimeError):
    """A workspace preset is invalid or cannot be launched."""


def _presets() -> list[dict]:
    try:
        data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return []
    rows = data.get("workspaces", []) if isinstance(data, dict) else []
    presets: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        preset_id = str(row.get("id", ""))
        name = str(row.get("name", "")).strip()
        if not _SAFE_ID.fullmatch(preset_id) or not name:
            continue
        raw_cwd = row.get("cwd", "~")
        cwd = Path("~" if raw_cwd is None else str(raw_cwd)).expanduser()
        apps: list[dict] = []
        for app in row.get("apps", []) if isinstance(row.get("apps", []), list) else []:
            if not isinstance(app, dict):
                continue
            desktop_id = str(app.get("desktop_id", ""))
            if not _SAFE_DESKTOP.fullmatch(desktop_id):
                continue
            apps.append({"name": str(app.get("name", desktop_id)), "desktop_id": desktop_id})
        presets.append(
            {
                "id": preset_id,
                "name": name[:80],
                "cwd": str(cwd),
                "cwd_available": cwd.is_dir(),
                "open_cwd": bool(row.get("open_cwd", False)),
                "apps": apps,
            }
        )
    return presets


def list_workspaces() -> list[dict]:
    return _presets()


def get_workspace(preset_id: str) -> dict:
    for preset in _presets():
        if preset["id"] == preset_id:
            return preset
    raise WorkspaceError(f"unknown workspace: {preset_id}")


def launch_workspace(
    preset_id: str,
    *,
    runner: Callable = subprocess.Popen,
) -> dict:
    """Launch validated desktop IDs with exact argv and no shell."""
    preset = get_workspace(preset_id)
    if not preset["cwd_available"]:
        raise WorkspaceError("workspace directory is unavailable")
    commands: list[list[str]] = []
    if preset["open_cwd"]:
        opener = shutil.which("xdg-open")
        if not opener:
            raise WorkspaceError("xdg-open is unavailable")
        commands.append([opener, preset["cwd"]])
    launcher = shutil.which("gtk-launch")
    if preset["apps"] and not launcher:
        raise WorkspaceError("gtk-launch is unavailable")
    for app in preset["apps"]:
        commands.append([launcher, app["desktop_id"]])
    launched: list[str] = []
    for command in commands:
        try:
            runner(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise WorkspaceError(f"could not launch {command[-1]}") from exc
        launched.append(command[-1])
    return {"id": preset_id, "name": preset["name"], "launched": launched}
