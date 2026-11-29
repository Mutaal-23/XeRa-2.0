"""Provider fallback with a daily quota latch.

A primary provider is used until it reports quota/rate exhaustion. That failure
is latched for the rest of the local day, so every later call goes straight to
the fallback instead of paying another failing request. The latch resets on the
next date.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import AsyncIterator
from pathlib import Path

from hera.clock import now as owner_now
from hera.llm import Completion, Message, OpenAICompatible
from hera.settings import settings

_QUOTA_MARKERS = (
    "429",
    "resource_exhausted",
    "quota",
    "rate limit",
    "rate_limit",
    "insufficient_quota",
)


def quota_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _QUOTA_MARKERS)


class DailyFallback:
    """Duck-typed provider: primary normally, fallback after daily exhaustion."""

    def __init__(
        self,
        primary: OpenAICompatible,
        fallback: OpenAICompatible,
        state_path: Path,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.state_path = state_path
        self._lock = threading.Lock()
        self.model = primary.model

    def _exhausted_today(self) -> bool:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return data.get("date") == owner_now().date().isoformat()

    def _latch(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"date": owner_now().date().isoformat()}), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _use_fallback(self) -> bool:
        with self._lock:
            if self._exhausted_today():
                return True
            self._latch()
            return False

    def complete(self, messages: list[Message], **kwargs) -> Completion:
        if self._exhausted_today():
            return self.fallback.complete(messages, **kwargs)
        try:
            return self.primary.complete(messages, **kwargs)
        except Exception as exc:
            if not quota_error(exc):
                raise
            self._use_fallback()
            return self.fallback.complete(messages, **kwargs)

    async def astream(
        self,
        messages: list[Message],
        *,
        reasoning_effort: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AsyncIterator[str]:
        if cancel_event is not None and cancel_event.is_set():
            return
        if self._exhausted_today():
            async for delta in self.fallback.astream(
                messages, reasoning_effort=reasoning_effort, cancel_event=cancel_event
            ):
                yield delta
            return

        emitted = False
        try:
            async for delta in self.primary.astream(
                messages, reasoning_effort=reasoning_effort, cancel_event=cancel_event
            ):
                emitted = True
                yield delta
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                return
            # Once tokens were emitted, switching providers would duplicate or
            # corrupt the answer. Quota failures normally happen before tokens.
            if emitted or not quota_error(exc):
                raise
            self._use_fallback()
            async for delta in self.fallback.astream(
                messages, reasoning_effort=reasoning_effort, cancel_event=cancel_event
            ):
                yield delta


def fallback_state_path(name: str) -> Path:
    return Path(settings.data_dir) / f"{name}-fallback.json"
