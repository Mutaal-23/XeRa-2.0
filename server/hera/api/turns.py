"""Turns: the streaming conversation endpoint.

POST /api/v1/turns streams the answer as Server-Sent Events
(``turn.started``, ``turn.token``, ``turn.ended``) and publishes the same
events to the session timeline so every surface stays consistent.

The caller consumes either this stream or the shared
``/api/v1/sessions/{id}/events`` stream — not both for the same turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from hera.agents import get as get_agent
from hera.behavior import director
from hera.classify import (
    detect_mode,
    detect_reasoning,
    needs_capability_scan,
    needs_progress_check,
    opencode_mode_for,
    requested_browser_open,
    requested_selfie_outfit,
)
from hera.events import Event, EventType, bus
from hera.explicit_memory import remember_explicit
from hera.lanes import build as build_lane
from hera.limits import turn_limiter
from hera.memory import RecallCandidate
from hera.orchestration import (
    build_plan,
    new_turn_id,
    record_brief,
    resolve_routing,
    run_turn,
)
from hera.persona import Mode
from hera.settings import settings
from hera.state import get_memory, get_persona
from hera.wardrobe import label as outfit_label
from hera.wardrobe import payload as outfit_payload
from hera.wardrobe import sync as sync_outfit

log = logging.getLogger("hera.turns")

router = APIRouter(prefix="/api/v1/turns", tags=["turns"])


class TurnRequest(BaseModel):
    session_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=settings.max_turn_chars)
    agent: str = "hera"
    mode: str | None = None
    reasoning_effort: str | None = None
    route: str = "auto"  # auto | voice | brain


_ROUTES = {"auto", "voice", "brain"}
_ACTIVE_TURNS: dict[str, tuple[str, str, threading.Event]] = {}
_TURN_SLOTS = asyncio.Semaphore(settings.max_concurrent_turns)


def _opencode_ready() -> bool:
    """True when the local OpenCode CLI can actually be delegated to."""
    try:
        from hera import opencode as opencode_mod

        return opencode_mod.available()
    except Exception:  # noqa: BLE001 - delegation is optional, never fatal
        return False


def _mode(raw: str) -> Mode:
    try:
        return Mode(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"unknown mode: {raw}") from None


def _format(event: Event) -> str:
    return f"event: {event.type.value}\ndata: {event.to_json()}\n\n"


@router.post("/{turn_id}/cancel")
async def cancel_turn(turn_id: str) -> dict:
    active = _ACTIVE_TURNS.get(turn_id)
    if active is None:
        raise HTTPException(status_code=404, detail="turn is not active")
    session_id, _agent, cancel_event = active
    cancel_event.set()
    await bus.publish(
        EventType.SPEECH_INTERRUPTED,
        session_id,
        {"turn_id": turn_id, "source": "owner"},
        turn_id=turn_id,
    )
    return {"turn_id": turn_id, "cancelled": True}


def _lane_ready(agent: str):
    """Build a lane, or return None when it is unknown or unconfigured."""
    try:
        return build_lane(agent)
    except (RuntimeError, KeyError):
        return None


async def _hybrid_recall(memory, text: str, agent: str) -> list[RecallCandidate]:
    """Best-effort FTS/vector recall; FTS still works without an embedder."""
    try:
        from hera.embeddings import from_settings
        from hera.semantic import hybrid_recall

        embedder = from_settings()
        return await asyncio.to_thread(
            hybrid_recall,
            memory,
            text,
            embedder=embedder,
            k=3,
            agent_id=agent,
        )
    except Exception:
        log.debug("hybrid recall skipped", exc_info=True)
        return []


def _document_context(memory, text: str, agent: str) -> list[str]:
    """Hybrid (BM25 + vector) excerpts, keyword-only when no embedder is ready."""
    if get_agent(agent).privacy_scope == "scratch":
        return []
    from hera.embeddings import from_settings
    from hera.semantic import hybrid_document_search

    rows = hybrid_document_search(
        memory, text, embedder=from_settings(), k=3, agent=agent
    )
    return [
        f"Document {row['document_id']}: {row['title']} ({row['filename']}) "
        f"[chunk {row['chunk_index'] + 1}]: {row['text'][:1800]}"
        for row in rows
    ]


def _is_approval(text: str) -> bool:
    return text.strip().lower().strip(".!?") in {
        "yes", "yep", "approve", "approved", "ok", "okay", "go ahead", "do it"
    }


def _pending_approval_for_session(memory, session_id: str, agent: str) -> int | None:
    for pending in memory.approvals_pending(limit=50):
        raw = memory.meta_get(f"pending_turn:{pending['id']}")
        if not raw:
            continue
        try:
            turn = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if turn.get("session_id") != session_id:
            continue
        recent = memory.recent_messages(session_id, limit=2, agent=agent)
        if recent and recent[-1][0] == "assistant" and "approval" in recent[-1][1].lower():
            return pending["id"]
    return None


@router.post("", status_code=status.HTTP_200_OK)
async def create_turn(body: TurnRequest) -> StreamingResponse:
    if not bus.has_session(body.session_id):
        raise HTTPException(status_code=404, detail="unknown session")

    try:
        get_agent(body.agent)
    except KeyError:
        raise HTTPException(status_code=422, detail=f"unknown agent: {body.agent}") from None

    if body.route not in _ROUTES:
        raise HTTPException(status_code=422, detail=f"unknown route: {body.route}")

    memory = get_memory()
    if not turn_limiter.allow(body.session_id, settings.turn_rate_limit):
        raise HTTPException(status_code=429, detail="too many turns; slow down")
    pending_approval = _pending_approval_for_session(memory, body.session_id, body.agent)
    if pending_approval is not None and _is_approval(body.text):
        status = memory.approval_resolve(pending_approval, "approve")
        if status == "approved":
            memory.audit_append("user", "approval.resolve", f"{pending_approval}=approved")
            await bus.broadcast(
                EventType.APPROVAL_RESOLVED,
                {"approval_id": str(pending_approval), "decision": "approved"},
            )
            from hera.api.tools import _resume_approval_endpoint

            return await _resume_approval_endpoint(pending_approval, admitted=True)
    persona = get_persona()
    turn_id = new_turn_id()
    cancel_event = threading.Event()

    mode = _mode(body.mode) if body.mode else detect_mode(body.text)
    reasoning = body.reasoning_effort if body.reasoning_effort else detect_reasoning(body.text)

    frames: asyncio.Queue[str] = asyncio.Queue()

    async def publish(event_type: EventType, payload: dict) -> None:
        decisions = director.observe(body.session_id, body.agent, event_type, payload)
        event = await bus.publish(event_type, body.session_id, payload, turn_id=turn_id)
        await frames.put(_format(event))
        for decision in decisions:
            derived = await bus.publish(
                decision.event_type,
                body.session_id,
                decision.payload,
                turn_id=turn_id,
            )
            await frames.put(_format(derived))

    async def stream() -> AsyncIterator[str]:
        _ACTIVE_TURNS[turn_id] = (body.session_id, body.agent, cancel_event)
        task: asyncio.Task[None] | None = None
        try:
            async with _TURN_SLOTS:
                await publish(EventType.TURN_STARTED, {})
                await publish(EventType.TURN_STATUS, {"stage": "thinking", "label": "Thinking…"})

                async def run() -> None:
                    try:
                        await _run(
                            body, mode, reasoning, memory, persona, turn_id, publish,
                            cancel_event=cancel_event,
                        )
                    except Exception as exc:
                        log.exception("turn %s failed", turn_id)
                        await publish(EventType.ERROR, {"message": f"{type(exc).__name__}"})
                        await publish(
                            EventType.TURN_ENDED,
                            {"degraded": True, "cancelled": cancel_event.is_set()},
                        )
                    finally:
                        await frames.put(None)

                task = asyncio.create_task(run())
                while True:
                    frame = await frames.get()
                    if frame is None:
                        break
                    yield frame
                await task
        finally:
            if task is not None and not task.done():
                cancel_event.set()
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            _ACTIVE_TURNS.pop(turn_id, None)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _run(
    body: TurnRequest,
    mode: Mode,
    reasoning: str | None,
    memory,
    persona,
    turn_id: str,
    publish,
    cancel_event: threading.Event | None = None,
) -> None:
    """Execute one turn: a single lane, or Hera's two-mind routing."""
    # Capture history before recording the current user message so it is not
    # duplicated in the model context.
    history = memory.recent_messages(body.session_id, limit=40, agent=body.agent)
    # The user's message is recorded exactly once, before any lane runs.
    memory.message_add(body.session_id, "user", "user", body.text)
    if body.agent == "hera":
        remember_explicit(memory, body.text)
    outfit, outfit_changed = sync_outfit(memory, text=body.text, agent=body.agent)
    if outfit_changed:
        await publish(EventType.AVATAR_OUTFIT, outfit_payload(outfit, agent=body.agent))
    candidates = (
        []
        if get_agent(body.agent).privacy_scope == "scratch"
        else await _hybrid_recall(memory, body.text, body.agent)
    )
    memory.mark_recalled([candidate.journal_id for candidate in candidates])
    recalled = [memory.format_recall(candidate) for candidate in candidates]
    recalled.extend(memory.graph_recall(body.text, agent_id=body.agent, limit=5))
    document_context = await asyncio.to_thread(
        _document_context, memory, body.text, body.agent
    )
    selfie_outfit = (
        requested_selfie_outfit(body.text) if body.agent == "hera" else None
    )
    forced_tool_call = (
        {"tool": "avatar.selfie", "args": {"outfit": selfie_outfit}}
        if selfie_outfit is not None
        else None
    )
    # Work is delegated to the coding agent instead of being talked through by
    # the chat model. It is still approval-gated, and the reply comes back in
    # Hera's own voice.
    if (
        forced_tool_call is None
        and body.agent == "hera"
        and mode is Mode.WORK
        and len(body.text.split()) >= 3
        and _opencode_ready()
    ):
        forced_tool_call = {
            "tool": "opencode.run",
            "args": {
                "prompt": body.text.strip()[:3800],
                "mode": opencode_mode_for(body.text),
            },
        }

    if forced_tool_call is None and needs_progress_check(body.text):
        # Answer from the record, never from improvisation. An empty record is
        # itself the answer: she has not started anything yet.
        forced_tool_call = {"tool": "task.list", "args": {}}

    if forced_tool_call is None and needs_capability_scan(body.text):
        # "Just do it" names no target. Read the real capability state first so
        # the answer is grounded instead of a guess or a refusal.
        forced_tool_call = {"tool": "system.status", "args": {}}
    browser_url = requested_browser_open(body.text)
    if forced_tool_call is None and browser_url is not None:
        # An explicit URL plus an "open" verb is deterministic: the browser
        # should actually open it instead of the model narrating that it did.
        forced_tool_call = {"tool": "browser.open", "args": {"url": browser_url}}
    previous_session = (
        memory.previous_session_context(body.session_id) if body.agent == "hera" else None
    )

    if body.agent != "hera":
        provider = build_lane(body.agent)
        await publish(EventType.TURN_STAGE, {"stage": "speaking", "model": provider.model})
        plan = build_plan(
            question=body.text,
            persona=persona,
            memory=memory,
            agent=body.agent,
            mode=mode,
            reasoning_effort=reasoning,
            history=history,
            recalled=recalled,
            document_context=document_context,
            previous_session=previous_session,
        )
        await run_turn(
            plan=plan,
            make_deltas=lambda messages: provider.astream(
                messages, reasoning_effort=plan.reasoning_effort,
                cancel_event=cancel_event,
            ),
            memory=memory,
            emit=publish,
            question=body.text,
            model=provider.model,
            session_id=body.session_id,
            persist_user=False,
            turn_id=turn_id,
            cancel_event=cancel_event,
            forced_tool_call=forced_tool_call,
        )
        await publish(
            EventType.TURN_ENDED,
            {"degraded": False, "cancelled": cancel_event is not None and cancel_event.is_set()},
        )
        return

    # Hera: two minds. Brain reasons, voice renders.
    brain = _lane_ready("hera-brain")
    voice = _lane_ready("hera")
    routing = resolve_routing(
        mode=mode,
        reasoning=reasoning,
        route=body.route,
        brain_ready=brain is not None,
        voice_ready=voice is not None,
    )
    if forced_tool_call is not None:
        routing = resolve_routing(
            mode=mode,
            reasoning=reasoning,
            route="voice",
            brain_ready=brain is not None,
            voice_ready=voice is not None,
        )
    if routing.action == "none":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="no intelligence lane configured for hera",
        )

    if routing.action == "brain":
        await publish(EventType.TURN_STAGE, {"stage": "thinking", "model": brain.model})
        plan = build_plan(
            question=body.text,
            persona=persona,
            memory=memory,
            agent=body.agent,
            mode=mode,
            reasoning_effort=reasoning,
            history=history,
            kind="brain",
            recalled=recalled,
            document_context=document_context,
            previous_session=previous_session,
        )
        await run_turn(
            plan=plan,
            make_deltas=lambda messages: brain.astream(
                messages, reasoning_effort=plan.reasoning_effort,
                cancel_event=cancel_event,
            ),
            memory=memory,
            emit=publish,
            question=body.text,
            model=brain.model,
            session_id=body.session_id,
            lane="hera-brain",
            persist_user=False,
            turn_id=turn_id,
            cancel_event=cancel_event,
            forced_tool_call=forced_tool_call,
        )
    elif routing.action == "voice":
        await publish(EventType.TURN_STAGE, {"stage": "speaking", "model": voice.model})
        plan = build_plan(
            question=body.text,
            persona=persona,
            memory=memory,
            agent=body.agent,
            mode=mode,
            reasoning_effort=reasoning,
            history=history,
            recalled=recalled,
            document_context=document_context,
            previous_session=previous_session,
            outfit=outfit_label(outfit, body.agent),
        )
        await run_turn(
            plan=plan,
            make_deltas=lambda messages: voice.astream(messages, cancel_event=cancel_event),
            memory=memory,
            emit=publish,
            question=body.text,
            model=voice.model,
            session_id=body.session_id,
            persist_user=False,
            turn_id=turn_id,
            cancel_event=cancel_event,
            forced_tool_call=forced_tool_call,
        )
    else:  # consult: brain reasons, then voice renders its brief.
        await publish(EventType.TURN_STAGE, {"stage": "thinking", "model": brain.model})
        brain_plan = build_plan(
            question=body.text,
            persona=persona,
            memory=memory,
            agent=body.agent,
            mode=mode,
            reasoning_effort=reasoning,
            history=history,
            kind="brain",
            recalled=recalled,
            document_context=document_context,
            previous_session=previous_session,
            concise=True,
        )
        # The brief is a handoff for the voice, not the answer itself, so it
        # does not need deep reasoning. Measured on the same work prompt:
        # effort=high 2.95s (and can spend the whole budget before writing
        # anything), effort=low 1.89s. Low effort reaches the spoken answer
        # about 3s sooner with no loss of substance.
        started = time.monotonic()
        try:
            brief = (
                await asyncio.to_thread(
                    brain.complete,
                    brain_plan.messages,
                    reasoning_effort="low",
                    max_tokens=settings.brief_max_tokens,
                )
            ).content
            ok = bool(brief.strip())
        except Exception:
            brief = ""
            ok = False
            log.exception("brain brief failed for turn %s", turn_id)
        record_brief(
            memory=memory,
            question=body.text,
            brief=brief,
            model=brain.model,
            ok=ok,
            seconds=time.monotonic() - started,
        )

        await publish(EventType.TURN_STAGE, {"stage": "speaking", "model": voice.model})
        voice_plan = build_plan(
            question=body.text,
            persona=persona,
            memory=memory,
            agent=body.agent,
            mode=mode,
            reasoning_effort=reasoning,
            history=history,
            brief=brief,
            recalled=recalled,
            document_context=document_context,
            previous_session=previous_session,
            outfit=outfit_label(outfit, body.agent),
        )
        await run_turn(
            plan=voice_plan,
            make_deltas=lambda messages: voice.astream(messages, cancel_event=cancel_event),
            memory=memory,
            emit=publish,
            question=body.text,
            model=voice.model,
            session_id=body.session_id,
            persist_user=False,
            turn_id=turn_id,
            cancel_event=cancel_event,
            forced_tool_call=forced_tool_call,
        )

    await publish(
        EventType.TURN_ENDED,
        {"degraded": routing.degraded, "cancelled": cancel_event is not None and cancel_event.is_set()},
    )


@router.get("/agents")
def list_agents() -> dict[str, list[str]]:
    """Which agents may answer a turn. Keys are agent names."""
    from hera.agents import load as load_agents

    return {"agents": sorted(load_agents())}
