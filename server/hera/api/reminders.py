"""Reminders: create, list and complete commitments.

The schedule is parsed from natural language on the way in; the store keeps the
structured ``due_at`` and ``recurrence``.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from hera.clock import utc_iso, utc_now
from hera.memory import MemoryStore
from hera.reminders import parse_schedule
from hera.state import get_memory

router = APIRouter(prefix="/api/v1/reminders", tags=["reminders"])


class CreateReminder(BaseModel):
    text: str = Field(min_length=1)


class CompleteReminder(BaseModel):
    status: str = "done"


def _public(row: dict) -> dict:
    return {k: row[k] for k in ("id", "text", "due_at", "recurrence", "status")}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_reminder(body: CreateReminder) -> dict:
    memory: MemoryStore = get_memory()
    schedule = parse_schedule(body.text)
    due_at = utc_iso(schedule.due_at) if schedule.due_at else None
    reminder_id = memory.commitment_add(body.text, due_at, schedule.recurrence)
    memory.audit_append("hera", "reminder.add", body.text[:120])
    return {"id": reminder_id, "text": body.text, "due_at": due_at, "recurrence": schedule.recurrence}


@router.get("")
def list_reminders() -> list[dict]:
    return [_public(r) for r in get_memory().commitment_list("open")]


@router.get("/due")
def due_reminders() -> list[dict]:
    now = utc_now().isoformat(timespec="seconds")
    return [_public(r) for r in get_memory().commitment_due(now)]


@router.post("/{reminder_id}/complete")
def complete_reminder(reminder_id: int) -> dict:
    memory = get_memory()
    if memory.commitment_get(reminder_id) is None:
        raise HTTPException(status_code=404, detail="unknown reminder")
    memory.commitment_complete(reminder_id)
    memory.audit_append("hera", "reminder.done", str(reminder_id))
    return {"id": reminder_id, "status": "done"}
