"""Semantic event timeline.

One timeline feeds the UI, the avatar, voice captions and task surfaces.
Consumers translate events; they never decide behaviour.

See ``contracts/events.schema.json`` for the published contract.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from hera.settings import settings


class EventType(str, Enum):
    SESSION_STARTED = "session.started"
    SESSION_ENDED = "session.ended"
    TURN_STARTED = "turn.started"
    TURN_STAGE = "turn.stage"
    TURN_STATUS = "turn.status"
    TURN_TOKEN = "turn.token"
    TURN_ENDED = "turn.ended"
    TURN_CLEARED = "turn.cleared"
    AVATAR_STATE = "avatar.state"
    AVATAR_OUTFIT = "avatar.outfit"
    CAPTION_UPDATED = "caption.updated"
    SPEECH_STARTED = "speech.started"
    SPEECH_AUDIO_CHUNK = "speech.audio_chunk"
    SPEECH_ENDED = "speech.ended"
    SPEECH_INTERRUPTED = "speech.interrupted"
    EMOTION_CHANGED = "emotion.changed"
    GESTURE_REQUESTED = "gesture.requested"
    TOUCH_DETECTED = "touch.detected"
    IMAGE_GENERATED = "image.generated"
    TASK_UPDATED = "task.updated"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    TOOL_RAN = "tool.ran"
    REMINDER_DUE = "reminder.due"
    NIGHTLY_EXTRACTED = "nightly.extracted"
    PERCEPTION_CAPTURED = "perception.captured"
    ERROR = "error"


TURN_SCOPED = {
    EventType.TURN_STARTED,
    EventType.TURN_STAGE,
    EventType.TURN_STATUS,
    EventType.TURN_TOKEN,
    EventType.TURN_ENDED,
    EventType.IMAGE_GENERATED,
    EventType.SPEECH_STARTED,
    EventType.SPEECH_AUDIO_CHUNK,
    EventType.SPEECH_ENDED,
    EventType.SPEECH_INTERRUPTED,
}


def _now() -> datetime:
    return datetime.now(UTC)


class Event(BaseModel):
    """One timeline entry."""

    type: EventType
    session_id: str = Field(min_length=1)
    seq: int = Field(ge=0)
    ts: datetime = Field(default_factory=_now)
    turn_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_json(self) -> str:
        return self.model_dump_json()


class UnknownSession(KeyError):
    """Raised when an event targets a session that does not exist."""


class EventBus:
    """In-memory fan-out with per-session monotonic sequence numbers.

    Replaced by a durable store when sessions must survive a restart. The
    interface stays the same so consumers do not change.
    """

    def __init__(self) -> None:
        self._seq: dict[str, int] = defaultdict(int)
        self._subscribers: dict[str, set[asyncio.Queue[Event]]] = defaultdict(set)
        self._history: dict[str, deque[Event]] = defaultdict(
            lambda: deque(maxlen=settings.event_history_size)
        )
        self._sessions: set[str] = set()
        self._lock = asyncio.Lock()

    def open_session(self, session_id: str, *, reset_history: bool = False) -> int:
        if not session_id:
            raise ValueError("session_id is required")
        if reset_history:
            self._history.pop(session_id, None)
        self._sessions.add(session_id)
        self._seq.setdefault(session_id, 0)
        return self._seq[session_id]

    def close_session(self, session_id: str) -> None:
        self._sessions.discard(session_id)
        event = Event(
            type=EventType.SESSION_ENDED,
            session_id=session_id,
            seq=self._next(session_id),
        )
        self._history[session_id].append(event)
        for queue in self._subscribers.pop(session_id, set()):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                queue.get_nowait()
                queue.put_nowait(event)

    def has_session(self, session_id: str) -> bool:
        return session_id in self._sessions

    def _next(self, session_id: str) -> int:
        self._seq[session_id] += 1
        return self._seq[session_id]

    async def publish(
        self,
        event_type: EventType,
        session_id: str,
        payload: dict[str, Any] | None = None,
        turn_id: str | None = None,
    ) -> Event:
        if not self.has_session(session_id):
            raise UnknownSession(session_id)
        if event_type in TURN_SCOPED and not turn_id:
            raise ValueError(f"{event_type.value} requires turn_id")

        async with self._lock:
            event = Event(
                type=event_type,
                session_id=session_id,
                seq=self._next(session_id),
                turn_id=turn_id,
                payload=payload or {},
            )
            self._history[session_id].append(event)
            for queue in list(self._subscribers[session_id]):
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    # A slow renderer must never terminate the producer. Drop
                    # its oldest queued event and keep the newest timeline state.
                    queue.get_nowait()
                    queue.put_nowait(event)
            return event

    def subscribe(self, session_id: str, maxsize: int = 256) -> asyncio.Queue[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)
        self._subscribers[session_id].add(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue[Event]) -> None:
        self._subscribers[session_id].discard(queue)

    def replay(self, session_id: str, last_event_id: int | None = None) -> list[Event]:
        """Return retained events after a reconnecting client's last sequence."""
        if last_event_id is None:
            return []
        return [event for event in self._history[session_id] if event.seq > last_event_id]

    async def broadcast(self, event_type: EventType, payload: dict[str, Any] | None = None) -> int:
        """Deliver a non-turn event to every active session's subscribers."""
        async with self._lock:
            delivered = 0
            for session_id in list(self._sessions):
                event = Event(
                    type=event_type,
                    session_id=session_id,
                    seq=self._next(session_id),
                    payload=payload or {},
                )
                self._history[session_id].append(event)
                for queue in list(self._subscribers[session_id]):
                    try:
                        queue.put_nowait(event)
                    except asyncio.QueueFull:
                        queue.get_nowait()
                        queue.put_nowait(event)
                delivered += 1
            return delivered


bus = EventBus()
