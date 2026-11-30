"""Small in-process admission controls for the single-owner service."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._calls = 0

    def allow(self, key: str, limit: int) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            self._calls += 1
            if self._calls % 256 == 0:
                stale = [
                    candidate
                    for candidate, timestamps in self._events.items()
                    if not timestamps or timestamps[-1] <= cutoff
                ]
                for candidate in stale:
                    self._events.pop(candidate, None)
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                return False
            events.append(now)
            if not events:
                self._events.pop(key, None)
            return True


class FailureLimiter:
    """Counts failures per key in a sliding window, for login throttling.

    Unlike ``SlidingWindowLimiter`` a check does not count as an event: only
    ``record`` advances the window, so successful calls can reset it.
    """

    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def blocked(self, key: str, limit: int) -> bool:
        if limit <= 0:
            return False
        cutoff = time.monotonic() - self.window_seconds
        with self._lock:
            events = self._events.get(key)
            if not events:
                return False
            while events and events[0] <= cutoff:
                events.popleft()
            if not events:
                self._events.pop(key, None)
                return False
            return len(events) >= limit

    def record(self, key: str) -> None:
        with self._lock:
            self._events[key].append(time.monotonic())

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


turn_limiter = SlidingWindowLimiter()
