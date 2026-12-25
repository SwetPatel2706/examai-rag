"""In-memory sliding-window rate limiting.

Counters live in this process: they reset on restart and are not shared
between workers. That is enough to stop one account from draining the LLM
quota on a single-instance deployment; several instances need a shared store.
"""
import math
import threading
import time
from collections import deque

from fastapi import HTTPException, status

_PRUNE_ABOVE_KEYS = 10_000


class SlidingWindowLimiter:
    def __init__(self, window_seconds: int, *, clock=time.monotonic):
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, limit: int) -> None:
        """Raise 429 when *key* has used up *limit*, without counting a hit."""
        with self._lock:
            self._reject_if_full(key, limit, self._clock())

    def hit(self, key: str, limit: int) -> None:
        """Count one call, or raise 429 when *limit* is already used up."""
        with self._lock:
            now = self._clock()
            self._reject_if_full(key, limit, now)
            self._add(key, now)

    def record(self, key: str) -> None:
        """Count one event that is only limited later, by ``check``."""
        with self._lock:
            self._add(key, self._clock())

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _add(self, key: str, now: float) -> None:
        if len(self._hits) > _PRUNE_ABOVE_KEYS:
            self._hits = {k: h for k, h in self._hits.items() if h[-1] > now - self.window}
        self._hits.setdefault(key, deque()).append(now)

    def _reject_if_full(self, key: str, limit: int, now: float) -> None:
        hits = self._hits.get(key)
        if hits is None:
            return
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if not hits:
            del self._hits[key]
        elif len(hits) >= limit:
            wait = max(1, math.ceil(hits[-limit] + self.window - now))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please try again in {_in_words(wait)}.",
                headers={"Retry-After": str(wait)},
            )


def _in_words(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second{'' if seconds == 1 else 's'}"
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minute{'' if minutes == 1 else 's'}"
