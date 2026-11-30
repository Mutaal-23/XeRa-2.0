from pathlib import Path

import pytest
import yaml

from hera import workspaces
from hera.workspaces import WorkspaceError, launch_workspace, list_workspaces


def _config(tmp_path, monkeypatch, data) -> None:
    path = tmp_path / "workspaces.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(workspaces, "CONFIG_PATH", path)


def test_lists_only_valid_presets(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        {
            "workspaces": [
                {"id": "focus", "name": "Focus", "cwd": str(tmp_path), "apps": []},
                {"id": "../bad", "name": "Bad", "cwd": str(tmp_path)},
                {"id": "unsafe-app", "name": "Unsafe", "cwd": str(tmp_path), "apps": [{"desktop_id": "bad;rm"}]},
            ]
        },
    )
    rows = list_workspaces()
    assert [row["id"] for row in rows] == ["focus", "unsafe-app"]
    assert rows[1]["apps"] == []


def test_null_yaml_cwd_means_home_not_a_literal_none_directory(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        {"workspaces": [{"id": "home", "name": "Home", "cwd": None, "apps": []}]},
    )
    row = list_workspaces()[0]
    assert row["cwd"] == str(Path.home())
    assert row["cwd_available"] is True


def test_launch_uses_exact_argv_without_shell(tmp_path, monkeypatch) -> None:
    _config(
        tmp_path,
        monkeypatch,
        {
            "workspaces": [
                {
                    "id": "focus",
                    "name": "Focus",
                    "cwd": str(tmp_path),
                    "open_cwd": True,
                    "apps": [{"name": "Browser", "desktop_id": "firefox"}],
                }
            ]
        },
    )
    monkeypatch.setattr(workspaces.shutil, "which", lambda name: f"/usr/bin/{name}")
    seen = []

    def runner(command, **kwargs):
        seen.append((command, kwargs))
        return object()

    result = launch_workspace("focus", runner=runner)
    assert result["launched"] == [str(tmp_path), "firefox"]
    assert seen[0][0] == ["/usr/bin/xdg-open", str(tmp_path)]
    assert seen[1][0] == ["/usr/bin/gtk-launch", "firefox"]
    assert all("shell" not in kwargs for _, kwargs in seen)


def test_unknown_or_unavailable_workspace_is_rejected(tmp_path, monkeypatch) -> None:
    _config(tmp_path, monkeypatch, {"workspaces": []})
    with pytest.raises(WorkspaceError):
        launch_workspace("missing")
