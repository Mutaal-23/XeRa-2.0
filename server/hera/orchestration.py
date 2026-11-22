"""Turn orchestration.

The pure planning step and the streaming run. The privacy gate decides what may
leave the device; the orchestrator decides how much of the approved material
fits. For now every conversational turn routes to Hera; automatic dispatch to
Xeno and the interns arrives with the skills layer.

``build_plan`` is pure and unit-tested. ``run_turn`` streams through a provider,
emits turn events, and writes the outbound ledger, journal and audit trail.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from hera.agents import get as get_agent
from hera.llm import Message
from hera.memory import MemoryStore
from hera.persona import Mode, Persona, compile_system

Emit = Callable[[str, dict], Awaitable[None]]

# Privacy scope determines what context may be injected.
_FULL = "full"   # facts + recall
_TASK = "task"   # recall only (task-scoped), no personal facts
_SCRATCH = "scratch"  # nothing personal


@dataclass
class TurnPlan:
    agent: str
    mode: Mode
    messages: list[Message]
    reasoning_effort: str | None = None


def build_plan(
    *,
    question: str,
    persona: Persona,
    memory: MemoryStore,
    agent: str = "hera",
    mode: Mode = Mode.NORMAL,
    reasoning_effort: str | None = None,
    history: list[tuple[str, str]] | None = None,
) -> TurnPlan:
    """Plan a turn: persona + profile in the system, recall and history in the turn.

    History is trimmed by privacy scope: full keeps a window, task keeps a small
    one, scratch keeps none. It is injected between the system prompt and the
    current question so the model sees the conversation in order.
    """
    spec = get_agent(agent)
    scope = spec.privacy_scope

    system = compile_system(persona, mode)
    if scope == _FULL:
        facts = memory.profile("user")
        if facts:
            block = "What you know about the user:\n" + "\n".join(
                f"- {f.attribute}: {f.value}" for f in facts
            )
            system = f"{system}\n\n{block}"

    user = question
    if scope in (_FULL, _TASK):
        recalled = memory.recall(question)
        if recalled:
            block = "Relevant memory:\n" + "\n".join(f"- {entry}" for entry in recalled)
            user = f"{block}\n\n{user}"

    # History: keep the newest N turns, oldest first in the message list.
    window = list(history or [])
    if scope == _FULL:
        window = window[-20:]
    elif scope == _TASK:
        window = window[-4:]
    else:
        window = []

    messages = [Message("system", system)]
    messages.extend(Message(role, content) for role, content in window)
    messages.append(Message("user", user))

    return TurnPlan(
        agent=agent,
        mode=mode,
        messages=messages,
        reasoning_effort=reasoning_effort,
    )


async def run_turn(
    *,
    plan: TurnPlan,
    deltas: AsyncIterator[str],
    memory: MemoryStore,
    emit: Emit,
    question: str,
    model: str,
    session_id: str,
) -> str:
    """Stream a planned turn, emitting token events and writing the audit trail."""
    memory.message_add(session_id, "user", "user", question)
    started = time.monotonic()
    chunks: list[str] = []
    ok = True
    try:
        async for delta in deltas:
            chunks.append(delta)
            await emit("turn.token", {"text": delta})
    except Exception:
        ok = False
        raise
    finally:
        answer = "".join(chunks)
        elapsed = time.monotonic() - started
        memory.message_add(session_id, plan.agent, "assistant", answer)
        memory.outbound_record(
            lane=plan.agent,
            agent=plan.agent,
            model=model,
            question=question,
            answer_chars=len(answer),
            ok=ok,
            seconds=elapsed,
        )
        memory.journal_add(f"user: {question}\n{plan.agent}: {answer}", agent_id=plan.agent)
        memory.audit_append(plan.agent, "turn", question[:120])
    return answer


def new_turn_id() -> str:
    return f"turn_{uuid.uuid4().hex[:16]}"
