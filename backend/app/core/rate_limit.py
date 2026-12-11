"""In-memory sliding-window limiter (PURE). Per-process only: resets on restart and is NOT shared
between multiple API worker processes. Acceptable for one server; move to the DB/Redis if scaled."""

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(
        self,
        max_events: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.max_events, self.window, self.clock, self.max_keys = (
            max_events,
            window_seconds,
            clock,
            max_keys,
        )
        self._events: dict[str, deque[float]] = {}

    def _prune(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window:
            q.popleft()

    def allow(self, key: str) -> tuple[bool, float]:
        """Record an attempt. Returns (allowed, retry_after_seconds)."""
        now = self.clock()
        if len(self._events) > self.max_keys:
            for k in [k for k, q in self._events.items() if not q or q[-1] <= now - self.window]:
                del self._events[k]
        q = self._events.setdefault(key, deque())
        self._prune(q, now)
        if len(q) >= self.max_events:
            return False, q[0] + self.window - now
        q.append(now)
        return True, 0.0

    def check(self, key: str) -> tuple[bool, float]:
        """Would one more event be allowed? Records nothing. Returns (allowed, retry_after_seconds)."""
        now = self.clock()
        q = self._events.get(key)
        if q is None:
            return True, 0.0
        self._prune(q, now)
        if len(q) >= self.max_events:
            return False, q[0] + self.window - now
        return True, 0.0

    def record(self, key: str) -> None:
        """Count one event (used for failures only)."""
        now = self.clock()
        q = self._events.setdefault(key, deque())
        self._prune(q, now)
        q.append(now)

    def reset(self, key: str) -> None:
        self._events.pop(key, None)
