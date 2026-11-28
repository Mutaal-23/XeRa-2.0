"""Workspace preset listing and owner-triggered launches."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from hera.state import get_memory
from hera.workspaces import WorkspaceError, launch_workspace, list_workspaces

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.get("")
def workspaces() -> dict:
    return {"workspaces": list_workspaces()}


@router.post("/{preset_id}/launch")
def launch(preset_id: str) -> dict:
    try:
        result = launch_workspace(preset_id)
    except WorkspaceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    get_memory().audit_append("user", "workspace.launch", preset_id)
    return result
