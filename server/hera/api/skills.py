"""Read-only listing of owner-defined local skills.

Running stays behind the tool gate: ``POST /api/v1/tools/skill.run/run``.
"""

from __future__ import annotations

from fastapi import APIRouter

from hera.skills import list_skills

router = APIRouter(prefix="/api/v1/skills", tags=["skills"])


@router.get("")
def skills() -> dict:
    return {"skills": [skill.public() for skill in list_skills()]}
