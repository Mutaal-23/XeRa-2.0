"""Durable projects and their next step.

Every promise needs somewhere to live. A task records what was asked, the
current state, the one next action and any artifact produced. Updates are read
back before she answers "what's the update", so progress is reported from the
record instead of being improvised (D-074).

Stored in ``meta`` as ``task:<id>`` rows: no schema migration, and the same
store that already survives restarts.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

STATUSES = ("active", "blocked", "done", "dropped")
MAX_TEXT = 400


def _key(task_id: str) -> str:
    return f"task:{task_id}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def create(
    memory,
    *,
    title: str,
    goal: str = "",
    next_step: str = "",
    session_id: str = "",
    agent: str = "hera",
) -> dict:
    task_id = uuid.uuid4().hex[:10]
    row = {
        "id": task_id,
        "title": title.strip()[:MAX_TEXT],
        "goal": goal.strip()[:MAX_TEXT],
        "next_step": next_step.strip()[:MAX_TEXT],
        "status": "active",
        "artifacts": [],
        "created_at": _now(),
        "updated_at": _now(),
        "session_id": session_id,
        "agent": agent,
    }
    memory.meta_set(_key(task_id), json.dumps(row))
    return row


def get(memory, task_id: str) -> dict | None:
    raw = memory.meta_get(_key(task_id))
    if not raw:
        return None
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    return row if isinstance(row, dict) else None


def update(memory, task_id: str, **fields: Any) -> dict:
    row = get(memory, task_id)
    if row is None:
        raise KeyError(f"unknown task: {task_id}")
    if "status" in fields and fields["status"] is not None:
        status = str(fields["status"]).strip().lower()
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        row["status"] = status
    for key in ("title", "goal", "next_step"):
        value = fields.get(key)
        if isinstance(value, str) and value.strip():
            row[key] = value.strip()[:MAX_TEXT]
    artifact = fields.get("artifact")
    if isinstance(artifact, str) and artifact.strip():
        row.setdefault("artifacts", []).append(artifact.strip()[:MAX_TEXT])
        row["artifacts"] = row["artifacts"][-20:]
    row["updated_at"] = _now()
    memory.meta_set(_key(task_id), json.dumps(row))
    return row


def all_tasks(memory) -> list[dict]:
    rows: list[dict] = []
    for _, value in memory.meta_items(prefix="task:"):
        try:
            row = json.loads(value)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("id"):
            rows.append(row)
    rows.sort(key=lambda row: row.get("updated_at") or "", reverse=True)
    return rows


def list_tasks(memory, *, status: str | None = None, limit: int = 5) -> list[dict]:
    rows = all_tasks(memory)
    if status:
        rows = [row for row in rows if row.get("status") == status]
    return rows[:limit]


def active(memory) -> list[dict]:
    return [row for row in all_tasks(memory) if row.get("status") == "active"]


def render(row: dict) -> str:
    """One compact line per task, used in prompts and tool results."""
    parts = [f"[{row['id']}] {row['title']} — {row['status']}"]
    if row.get("next_step"):
        parts.append(f"next: {row['next_step']}")
    if row.get("artifacts"):
        parts.append(f"made: {', '.join(str(a)[:60] for a in row['artifacts'][-3:])}")
    if row.get("updated_at"):
        parts.append(f"updated {row['updated_at'][:16].replace('T', ' ')}")
    return " | ".join(parts)


def find(memory, needle: str) -> dict | None:
    """Best-effort task match for a job that names its project."""
    wanted = needle.strip().lower()
    if not wanted:
        return None
    for row in all_tasks(memory):
        if row["id"] == wanted or wanted in row["title"].lower():
            return row
    return None
