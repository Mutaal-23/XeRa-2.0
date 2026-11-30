"""Tool and approval endpoints.

Tools run behind the permission gate in ``hera.tools``. A tool that needs
approval returns a pending approval and emits ``approval.requested``; the owner
resolves it, then the caller re-runs the tool with the approval id.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from hera.behavior import director
from hera.events import EventType, bus
from hera.lanes import build as build_lane
from hera.limits import turn_limiter
from hera.llm import Message
from hera.memory import MemoryStore
from hera.orchestration import TurnPlan, run_turn, tool_status
from hera.persona import Mode
from hera.settings import settings
from hera.state import get_memory
from hera.tools import all_tools, register_builtin, run_tool, set_tool_enabled
from hera.tools import get as get_tool

log = logging.getLogger("hera.tools")

router = APIRouter(prefix="/api/v1", tags=["tools"])

register_builtin()


class RunTool(BaseModel):
    args: dict = Field(default_factory=dict)
    session_id: str | None = None
    approval_id: int | None = None


class SetToolEnabled(BaseModel):
    enabled: bool


class ResolveApproval(BaseModel):
    decision: str  # approve | deny


@router.get("/tools")
def list_tools() -> dict:
    return {"tools": [t.public() for t in all_tools()]}


@router.post("/tools/{name}/enable")
def set_tool_enabled_endpoint(name: str, body: SetToolEnabled) -> dict:
    try:
        tool = set_tool_enabled(name, body.enabled)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown tool: {name}") from None
    get_memory().audit_append("user", "tool.enabled", f"{name}={body.enabled}")
    return tool.public()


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

    if body.approval_id is not None and result["status"] in {
        "ok", "denied", "expired", "consumed"
    }:
        memory.meta_delete(f"pending_turn:{body.approval_id}")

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

    if result["status"] == "ok" and body.session_id and bus.has_session(body.session_id):
        await bus.publish(
            EventType.TOOL_RAN, body.session_id, {"tool": name, "status": "ok"}
        )
    return result


@router.post("/approvals/{approval_id}/resolve")
async def resolve_approval_endpoint(approval_id: int, body: ResolveApproval) -> dict:
    if body.decision not in ("approve", "deny"):
        raise HTTPException(status_code=422, detail="decision must be approve or deny")

    memory = get_memory()
    current = memory.approval_status(approval_id)
    if current is None:
        raise HTTPException(status_code=404, detail="unknown approval") from None
    if current != "pending":
        # A consumed, denied or expired approval must not be resolved again.
        if current in ("denied", "expired"):
            memory.meta_delete(f"pending_turn:{approval_id}")
        raise HTTPException(
            status_code=409, detail=f"approval is not pending ({current})"
        ) from None

    new_status = memory.approval_resolve(approval_id, body.decision)
    if new_status is None:
        raise HTTPException(status_code=404, detail="unknown approval") from None
    if new_status in ("denied", "expired"):
        # Drop any interrupted turn so a denied/expired request cannot resume.
        memory.meta_delete(f"pending_turn:{approval_id}")

    memory.audit_append("user", "approval.resolve", f"{approval_id}={new_status}")
    await bus.broadcast(
        EventType.APPROVAL_RESOLVED,
        {"approval_id": str(approval_id), "decision": new_status},
    )
    return {"approval_id": approval_id, "status": new_status}


@router.post("/approvals/{approval_id}/resume")
async def resume_approval_endpoint(approval_id: int) -> StreamingResponse:
    return await _resume_approval_endpoint(approval_id)


async def _resume_approval_endpoint(
    approval_id: int, *, admitted: bool = False
) -> StreamingResponse:
    """Run an approved tool and continue the interrupted turn."""
    memory = get_memory()
    current = memory.approval_status(approval_id)
    if current != "approved":
        if current in ("consumed", "denied", "expired"):
            memory.meta_delete(f"pending_turn:{approval_id}")
        raise HTTPException(status_code=409, detail="approval is not approved")

    raw = memory.meta_get(f"pending_turn:{approval_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="no pending turn for this approval")
    try:
        pending = json.loads(raw)
    except (TypeError, ValueError):
        raise HTTPException(status_code=500, detail="pending turn is corrupt") from None

    session_id = pending.get("session_id")
    turn_id = pending.get("turn_id")
    if not session_id or not turn_id:
        raise HTTPException(status_code=500, detail="pending turn is corrupt")
    if not bus.has_session(session_id):
        raise HTTPException(status_code=404, detail="session is no longer open")

    from hera.api.turns import _ACTIVE_TURNS, _TURN_SLOTS

    if not admitted and not turn_limiter.allow(session_id, settings.turn_rate_limit):
        raise HTTPException(status_code=429, detail="too many turns; slow down")
    cancel_event = threading.Event()
    frames: asyncio.Queue[str | None] = asyncio.Queue()

    async def publish(event_type: EventType, payload: dict) -> None:
        agent = pending.get("agent", "hera")
        decisions = director.observe(session_id, agent, event_type, payload)
        event = await bus.publish(event_type, session_id, payload, turn_id=turn_id)
        await frames.put(
            f"event: {event.type.value}\ndata: {event.to_json()}\n\n"
        )
        for decision in decisions:
            derived = await bus.publish(
                decision.event_type,
                session_id,
                decision.payload,
                turn_id=turn_id,
            )
            await frames.put(
                f"event: {derived.type.value}\ndata: {derived.to_json()}\n\n"
            )

    async def execute() -> None:
        await publish(EventType.TURN_STARTED, {})
        await publish(EventType.TURN_CLEARED, {})
        stage, label = tool_status(pending["tool"])
        await publish(EventType.TURN_STATUS, {"stage": stage, "label": label, "tool": pending["tool"]})
        try:
            result = await run_tool(
                pending["tool"], pending.get("args", {}), memory, approval_id=approval_id
            )
        except Exception as exc:
            log.exception("approved tool resume failed")
            await publish(EventType.ERROR, {"message": type(exc).__name__})
            await publish(EventType.TURN_ENDED, {"degraded": True})
            return

        if result.get("status") != "ok":
            await publish(
                EventType.ERROR,
                {"message": f"tool {result.get('status')}: {result.get('detail', '')}"},
            )
            await publish(EventType.TURN_ENDED, {"degraded": True})
            return

        media = result.get("media")
        if media:
            await publish(
                EventType.IMAGE_GENERATED,
                {
                    "id": str(media.get("id", "")),
                    "url": str(media.get("url", "")),
                    "alt": str(media.get("alt", "Generated image")),
                    "media_type": str(media.get("media_type", "image/png")),
                },
            )
        memory.meta_delete(f"pending_turn:{approval_id}")
        summary = str(result.get("text") or json.dumps(result))[:1500]
        await publish(EventType.TOOL_RAN, {"tool": pending["tool"], "result": summary})
        await publish(EventType.TURN_STATUS, {"stage": "thinking", "label": "Thinking…"})
        messages = [Message(m["role"], m["content"]) for m in pending.get("messages", [])]
        messages.append(Message("user", f"Tool `{pending['tool']}` result:\n{summary}"))
        plan = TurnPlan(
            agent=pending.get("agent", "hera"),
            mode=Mode.NORMAL,
            messages=messages,
        )
        lane = pending.get("lane") or pending.get("agent", "hera")
        try:
            provider = build_lane(lane)
            await run_turn(
                plan=plan,
                make_deltas=lambda msgs: provider.astream(msgs, cancel_event=cancel_event),
                memory=memory,
                emit=publish,
                question=pending.get("question", ""),
                model=pending.get("model", provider.model),
                session_id=session_id,
                lane=lane,
                persist_user=False,
                turn_id=turn_id,
                media_id=str(media["id"]) if media else None,
                cancel_event=cancel_event,
            )
            await publish(
                EventType.TURN_ENDED,
                {"degraded": False, "cancelled": cancel_event.is_set()},
            )
        except Exception as exc:
            log.exception("approved turn resume failed")
            await publish(EventType.ERROR, {"message": type(exc).__name__})
            await publish(EventType.TURN_ENDED, {"degraded": True})

    async def stream() -> None:
        _ACTIVE_TURNS[turn_id] = (session_id, pending.get("agent", "hera"), cancel_event)
        try:
            async with _TURN_SLOTS:
                await execute()
        except Exception as exc:
            log.exception("approved tool resume failed")
            await publish(EventType.ERROR, {"message": type(exc).__name__})
            await publish(EventType.TURN_ENDED, {"degraded": True})
        finally:
            _ACTIVE_TURNS.pop(turn_id, None)
            await frames.put(None)

    async def frames_out() -> AsyncIterator[str]:
        task = asyncio.create_task(stream())
        try:
            while True:
                frame = await frames.get()
                if frame is None:
                    break
                yield frame
            await task
        finally:
            if not task.done():
                cancel_event.set()
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    return StreamingResponse(
        frames_out(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
