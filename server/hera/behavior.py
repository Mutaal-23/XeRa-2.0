"""Service-side behavior policy for avatar state, emotion and gestures."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from hera.events import EventType


@dataclass(frozen=True)
class Decision:
    event_type: EventType
    payload: dict


@dataclass
class _SessionBehavior:
    state: str = "idle"
    emotion: str = "calm"
    live: bool = False
    speaking: bool = False
    thinking: bool = False
    transcribing: bool = False
    transient_state: str | None = None
    transient_until: float = 0.0
    last_touch: float = 0.0
    last_auto_gesture: float = 0.0
    explicit_until: float = 0.0
    explicit_emotion: str | None = None


class BehaviorDirector:
    """Pure policy: clients report facts, the service chooses visible behavior."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        touch_cooldown: float = 1.2,
        auto_gesture_cooldown: float = 15.0,
    ) -> None:
        self._clock = clock
        self._touch_cooldown = touch_cooldown
        self._auto_gesture_cooldown = auto_gesture_cooldown
        self._sessions: dict[tuple[str, str], _SessionBehavior] = {}

    def _state(self, session_id: str, agent: str) -> _SessionBehavior:
        return self._sessions.setdefault((session_id, agent), _SessionBehavior())

    def snapshot(self, session_id: str, agent: str = "hera") -> dict:
        state = self._state(session_id, agent)
        return {"state": state.state, "emotion": state.emotion, "agent": agent}

    def forget(self, session_id: str) -> None:
        for key in [key for key in self._sessions if key[0] == session_id]:
            self._sessions.pop(key, None)

    def _select_state(self, state: _SessionBehavior, now: float) -> str | None:
        if state.transient_state and now < state.transient_until:
            return state.transient_state
        state.transient_state = None
        if state.speaking:
            return "speaking"
        if state.thinking or state.transcribing:
            return "thinking"
        if state.live:
            return "listening"
        return "idle"

    @staticmethod
    def _state_decision(state: _SessionBehavior, selected: str) -> list[Decision]:
        if state.state == selected:
            return []
        state.state = selected
        return [Decision(EventType.AVATAR_STATE, {"state": selected})]

    def _auto_gesture(self, state: _SessionBehavior, now: float) -> list[Decision]:
        if state.speaking or state.live or state.thinking or state.transcribing:
            return []
        if now - state.last_auto_gesture < self._auto_gesture_cooldown:
            return []
        pose = {"happy": "wave", "curious": "think", "relaxed": "shy"}.get(state.emotion)
        if not pose:
            return []
        state.last_auto_gesture = now
        return [
            Decision(
                EventType.GESTURE_REQUESTED,
                {"pose": pose, "duration_ms": 1800, "source": "behavior"},
            )
        ]

    def observe(
        self,
        session_id: str,
        agent: str,
        event_type: EventType | str,
        payload: dict | None = None,
        *,
        now: float | None = None,
    ) -> list[Decision]:
        payload = payload or {}
        now = now if now is not None else self._clock()
        state = self._state(session_id, agent)
        decisions: list[Decision] = []
        kind = event_type.value if isinstance(event_type, EventType) else str(event_type)

        if kind == "session.started":
            state.live = False
            state.thinking = False
            state.speaking = False
        elif kind == "turn.started":
            state.thinking = True
        elif kind == "turn.stage":
            stage = payload.get("stage")
            if stage == "thinking":
                state.thinking = True
            elif stage == "speaking":
                # The model is producing text; actual speech is reported separately.
                state.thinking = True
        elif kind == "turn.ended":
            state.thinking = False
            state.transcribing = False
        elif kind == "tool.ran" and payload.get("tool") == "avatar.set":
            state.explicit_until = now + 8.0
        elif kind == "emotion.changed":
            emotion = str(payload.get("emotion", "calm"))
            if payload.get("source") == "explicit":
                state.emotion = emotion
                state.explicit_emotion = emotion
                state.explicit_until = now + 8.0
            elif now < state.explicit_until and state.explicit_emotion:
                decisions.append(
                    Decision(
                        EventType.EMOTION_CHANGED,
                        {"emotion": state.explicit_emotion, "source": "explicit"},
                    )
                )
            else:
                state.emotion = emotion
        elif kind == "speech.started":
            state.speaking = True
            state.transient_state = None
        elif kind == "speech.ended":
            state.speaking = False
        elif kind == "speech.interrupted":
            state.speaking = False
            state.transient_state = "interrupted"
            state.transient_until = now + 1.2
        elif kind == "error":
            state.transient_state = "error"
            state.transient_until = now + 2.0

        selected = self._select_state(state, now)
        decisions.extend(self._state_decision(state, selected))
        if kind in {"turn.ended", "speech.ended"}:
            decisions.extend(self._auto_gesture(state, now))
        return decisions

    def fact(
        self,
        session_id: str,
        agent: str,
        fact: str,
        *,
        now: float | None = None,
    ) -> list[Decision]:
        now = now if now is not None else self._clock()
        state = self._state(session_id, agent)
        if fact == "listening":
            state.live = True
            return self._fact_state(session_id, agent, now)
        if fact == "not_listening":
            state.live = False
            return self._fact_state(session_id, agent, now)
        if fact == "transcribing":
            state.transcribing = True
            return self._fact_state(session_id, agent, now)
        event = {
            "speech_started": "speech.started",
            "speech_ended": "speech.ended",
            "speech_interrupted": "speech.interrupted",
        }.get(fact)
        if event is None:
            return []
        return self.observe(session_id, agent, event, {"source": "client"}, now=now)

    def _fact_state(self, session_id: str, agent: str, now: float | None) -> list[Decision]:
        state = self._state(session_id, agent)
        current = now if now is not None else self._clock()
        return self._state_decision(state, self._select_state(state, current))

    def touch(
        self,
        session_id: str,
        agent: str,
        region: str,
        *,
        now: float | None = None,
    ) -> list[Decision]:
        now = now if now is not None else self._clock()
        state = self._state(session_id, agent)
        if now - state.last_touch < self._touch_cooldown:
            return []
        state.last_touch = now
        emotion, pose = {
            "head": ("happy", "shy"),
            "chest": ("surprised", "wave"),
            "arm": ("surprised", "think"),
            "body": ("relaxed", "shy"),
        }.get(region, ("curious", "think"))
        state.emotion = emotion
        return [
            Decision(EventType.TOUCH_DETECTED, {"region": region, "agent": agent}),
            Decision(EventType.EMOTION_CHANGED, {"emotion": emotion, "source": "touch"}),
            Decision(
                EventType.GESTURE_REQUESTED,
                {"pose": pose, "duration_ms": 1200, "source": "touch"},
            ),
        ]


director = BehaviorDirector()
