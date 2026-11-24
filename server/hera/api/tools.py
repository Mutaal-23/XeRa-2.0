"""Tool and approval endpoints.

Tools run behind the permission gate in ``hera.tools``. A tool that needs
approval returns a pending approval and emits ``approval.requested``; the owner
resolves it, then the caller re-runs the tool with the approval id.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from hera.events import EventType, bus
from hera.memory import MemoryStore
from hera.state import get_memory
from hera.tools import all_tools, get as get_tool, register_builtin, run_tool

log = logging.getLogger("hera.tools")

router = APIRouter(prefix="/api/v1", tags=["tools"])

register_builtin()


class RunTool(BaseModel):
    args: dict = Field(default_factory=dict)
    session_id: str | None = None
    approval_id: int | None = None


class ResolveApproval(BaseModel):
    decision: str  # approve | deny


@router.get("/tools")
def list_tools() -> dict:
    return {"tools": [t.public() for t in all_tools()]}


@router.post("/tools/{name}/run")
async def run_tool_endpoint(name: str, body: RunTool) -> dict:
    try:
        get_tool(name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown tool: {name}") from None

    memory: MemoryStore = get_memory()
    try:
        result = await run_tool(name, body.args, memory, approval_id=body.approval_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if result["status"] == "pending" and body.approval_id is None:
        approval = memory.approval_get(result["approval_id"])
        if body.session_id and bus.has_session(body.session_id):
            await bus.publish(
                EventType.APPROVAL_REQUESTED,
                body.session_id,
                {
                    "approval_id": str(result["approval_id"]),
                    "action": name,
                    "expires_at": approval["expires_at"],
                },
            )
        return {
            "status": "pending",
            "approval_id": result["approval_id"],
            "tool": name,
            "expires_at": approval["expires_at"] if approval else None,
        }

    if result["status"] == "ok":
        if body.session_id and bus.has_session(body.session_id):
            await bus.publish(
                EventType.TOOL_RAN, body.session_id, {"tool": name, "status": "ok"}
            )
    return result


@router.post("/approvals/{approval_id}/resolve")
async def resolve_approval_endpoint(approval_id: int, body: ResolveApproval) -> dict:
    if body.decision not in ("approve", "deny"):
        raise HTTPException(status_code=422, detail="decision must be approve or deny")

    memory = get_memory()
    new_status = memory.approval_resolve(approval_id, body.decision)
    if new_status is None:
        raise HTTPException(status_code=404, detail="unknown approval") from None

    memory.audit_append("user", "approval.resolve", f"{approval_id}={new_status}")
    await bus.broadcast(
        EventType.APPROVAL_RESOLVED,
        {"approval_id": str(approval_id), "decision": new_status},
    )
    return {"approval_id": approval_id, "status": new_status}
