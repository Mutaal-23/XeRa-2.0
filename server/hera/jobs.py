"""Background delegation jobs.

An OpenCode run can take minutes. Holding a chat's SSE connection open for it
drops the stream, so a job is started immediately, the turn ends, and the
result is published back into the same session as a spontaneous turn when it
lands. The owner does not have to ask again or keep a window open.

Jobs are stored in ``meta`` so they survive a restart; a run that was in flight
when the process stopped is marked ``interrupted`` rather than ``running``
forever.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from hera.events import EventType, bus

log = logging.getLogger("hera.jobs")

_RUNNING: dict[str, asyncio.Task] = {}
MAX_RESULT = 4000


def _key(job_id: str) -> str:
    return f"job:{job_id}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def start(
    memory,
    *,
    session_id: str,
    agent: str,
    prompt: str,
    mode: str = "build",
    directory: str | None = None,
    model: str | None = None,
    timeout: int | None = None,
    task_id: str | None = None,
) -> dict:
    """Start a delegation and return its record immediately."""
    job_id = uuid.uuid4().hex[:12]
    row: dict[str, Any] = {
        "id": job_id,
        "session_id": session_id,
        "agent": agent,
        "prompt": prompt[:200],
        "mode": mode,
        "directory": directory,
        "model": model,
        "status": "running",
        "started_at": _now(),
        "finished_at": None,
        "summary": None,
        "task_id": task_id,
    }
    memory.meta_set(_key(job_id), json.dumps(row))
    _RUNNING[job_id] = asyncio.create_task(
        _run(
            memory,
            job_id,
            row,
            prompt=prompt,
            mode=mode,
            directory=directory,
            model=model,
            timeout=timeout,
        )
    )
    return row


async def _run(
    memory,
    job_id: str,
    row: dict[str, Any],
    *,
    prompt: str,
    mode: str,
    directory: str | None,
    model: str | None,
    timeout: int | None,
) -> None:
    from hera import opencode as opencode_mod

    try:
        result = await asyncio.to_thread(
            opencode_mod.run,
            prompt,
            directory=directory,
            model=model,
            agent=mode,
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001 - a job must never crash the server
        log.warning("delegation job %s failed: %s", job_id, type(exc).__name__)
        result = {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        _RUNNING.pop(job_id, None)

    row = {**row, "finished_at": _now()}
    if "error" in result:
        row["status"] = "error"
        row["summary"] = str(result["error"])[:400]
    else:
        row["status"] = "done"
        row["model"] = result.get("model")
        row["duration_s"] = result.get("duration_s")
        row["cost_usd"] = result.get("cost_usd")
        row["summary"] = (result.get("text") or "")[:400]
    memory.meta_set(_key(job_id), json.dumps(row))
    if row.get("task_id"):
        try:
            from hera import tasks as tasks_mod

            tasks_mod.update(
                memory,
                str(row["task_id"]),
                artifact=(
                    f"{row.get('model') or 'job'} finished in "
                    f"{row.get('duration_s')}s: {row.get('summary', '')[:200]}"
                ),
            )
        except (KeyError, ValueError):
            log.debug("job %s could not update its task", job_id)
    await _deliver(memory, row, result)


def _message(row: dict[str, Any], result: dict) -> str:
    if "error" in result:
        return f"The background job for “{row['prompt']}” failed: {str(result['error'])[:400]}"
    body = (result.get("text") or "(no answer text)").strip()
    if len(body) > MAX_RESULT:
        body = body[:MAX_RESULT].rstrip() + "\n… (truncated)"
    model = result.get("model") or ""
    seconds = result.get("duration_s")
    cost = result.get("cost_usd")
    meta = ", ".join(
        part
        for part in (
            model,
            f"{seconds}s" if seconds else "",
            f"${cost:.4f}" if isinstance(cost, (int, float)) else "",
        )
        if part
    )
    lead = f"Background job finished ({meta}):" if meta else "Background job finished:"
    return f"{lead}\n{body}"


async def _deliver(memory, row: dict[str, Any], result: dict) -> None:
    """Publish the finished job as a spontaneous turn in its session."""
    session_id = row["session_id"]
    turn_id = f"job_{row['id']}"
    text = _message(row, result)
    try:
        await bus.publish(EventType.TURN_STARTED, session_id, {}, turn_id=turn_id)
        await bus.publish(EventType.TURN_TOKEN, session_id, {"text": text}, turn_id=turn_id)
        await bus.publish(EventType.TURN_ENDED, session_id, {}, turn_id=turn_id)
    except Exception:
        log.debug("job delivery event failed", exc_info=True)
    try:
        memory.message_add(session_id, row["agent"], "assistant", text)
    except Exception:  # noqa: BLE001
        log.warning("job %s could not be stored", row["id"])


def list_jobs(memory, *, session_id: str | None = None, limit: int = 5) -> list[dict]:
    rows: list[dict] = []
    for key, value in memory.meta_items(prefix="job:"):
        try:
            row = json.loads(value)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if session_id is not None and row.get("session_id") != session_id:
            continue
        rows.append(row)
    rows.sort(key=lambda row: row.get("started_at") or "", reverse=True)
    return rows[:limit]


def recover(memory) -> int:
    """Mark jobs that were running when the process stopped."""
    changed = 0
    for key, value in memory.meta_items(prefix="job:"):
        try:
            row = json.loads(value)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("status") != "running":
            continue
        if row.get("id") in _RUNNING:
            continue
        row["status"] = "interrupted"
        row["finished_at"] = row.get("finished_at") or _now()
        memory.meta_set(key, json.dumps(row))
        changed += 1
    return changed
