"""Shared runtime state.

Single memory store and persona instance per process. Lazy so imports stay
cheap and tests can substitute.
"""

from __future__ import annotations

from hera.memory import MemoryStore
from hera.persona import Persona, load_persona
from hera.settings import settings

_memory: MemoryStore | None = None
_persona: Persona | None = None


def get_memory() -> MemoryStore:
    global _memory
    if _memory is None:
        _memory = MemoryStore(settings.db_path)
    return _memory


def get_persona() -> Persona:
    global _persona
    if _persona is None:
        _persona = load_persona()
    return _persona
