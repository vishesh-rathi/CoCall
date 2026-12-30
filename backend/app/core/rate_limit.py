"""Sliding-window rate limits, kept in this process: who may do how much, how often.

One backend process serves CoCall, so in-memory windows are exact. Behind several processes each
would allow the limit on its own; move the windows to a shared store before scaling out.
"""

import time
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable


class RateLimitedError(RuntimeError):
    """Someone went past a limit; they may try again after `retry_after_s` (the API answers
    429 with a Retry-After header)."""

    def __init__(self, what: str, retry_after_s: float) -> None:
        super().__init__(f"{what}; try again in {retry_after_s:.0f}s")
        self.retry_after_s = retry_after_s


class RateLimiter:
    """At most `limit` events per `window_s` for each key."""

    def __init__(
        self, limit: int, window_s: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if limit < 1 or window_s <= 0:
            raise ValueError("A rate limit needs a positive limit and window")
        self._limit = limit
        self._window_s = window_s
        self._clock = clock
        self._events: OrderedDict[Hashable, deque[float]] = OrderedDict()

    def try_acquire(self, key: Hashable, count: int = 1) -> bool:
        """Record `count` events for `key` if they fit in the window; False (nothing recorded)
        if they don't."""
        if count < 1:
            raise ValueError("An event count must be positive")
        now = self._clock()
        self._forget_idle(now)
        events = self._recent(key, now)
        if len(events) + count > self._limit:
            return False
        events.extend([now] * count)
        self._events[key] = events
        self._events.move_to_end(key)
        return True

    def give_back(self, key: Hashable) -> None:
        """Forget the latest event recorded for `key`: what it was for never happened."""
        events = self._events.get(key)
        if events:
            events.pop()
            if not events:
                del self._events[key]

    def retry_after(self, key: Hashable, count: int = 1) -> float:
        """Seconds until `count` more events for `key` would fit; 0 if they fit now."""
        if count < 1:
            raise ValueError("An event count must be positive")
        now = self._clock()
        events = self._recent(key, now)
        excess = len(events) + count - self._limit
        if excess <= 0:
            return 0.0
        if count > self._limit:
            return self._window_s
        return max(events[excess - 1] + self._window_s - now, 0.0)

    def _forget_idle(self, now: float) -> None:
        """Drop every key with nothing in its window, so keys of meetings long over (each
        meeting and person is a key) don't accumulate for the life of the process."""
        since = now - self._window_s
        # Ordered by last successful acquisition, so expired windows form a prefix.
        while self._events and next(iter(self._events.values()))[-1] <= since:
            self._events.popitem(last=False)

    def _recent(self, key: Hashable, now: float) -> deque[float]:
        events = self._events.get(key, deque())
        while events and events[0] <= now - self._window_s:
            events.popleft()
        if not events:
            # Forget idle keys, so one per meeting or person doesn't accumulate forever.
            self._events.pop(key, None)
        return events
