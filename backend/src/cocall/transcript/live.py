"""Live push of finalized Utterances to whoever is watching a meeting, within this process."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from cocall.transcript.model import MeetingId, Utterance

DEFAULT_MAX_QUEUED = 1000


class SubscriberFellBehindError(RuntimeError):
    """A subscriber stopped keeping up, so it missed Utterances and must catch up from storage."""


class _Subscription:
    def __init__(self, max_queued: int) -> None:
        self._queue = asyncio.Queue[Utterance](max_queued)
        self._fell_behind = False

    def offer(self, utterance: Utterance) -> None:
        try:
            self._queue.put_nowait(utterance)
        except asyncio.QueueFull:
            self._fell_behind = True

    def __aiter__(self) -> "_Subscription":
        return self

    async def __anext__(self) -> Utterance:
        # Only a full queue can fall behind, so the flag is seen once what was queued is drained.
        if self._fell_behind and self._queue.empty():
            raise SubscriberFellBehindError("Missed Utterances while the queue was full")
        return await self._queue.get()


class LiveTranscripts:
    """An UtteranceSink that fans each Utterance out to that meeting's current subscribers."""

    def __init__(self, *, max_queued: int = DEFAULT_MAX_QUEUED) -> None:
        self._max_queued = max_queued
        self._subscriptions: defaultdict[MeetingId, set[_Subscription]] = defaultdict(set)

    async def accept(self, utterance: Utterance) -> None:
        for subscription in self._subscriptions.get(utterance.meeting_id, ()):
            subscription.offer(utterance)

    @asynccontextmanager
    async def subscribe(self, meeting_id: MeetingId) -> AsyncGenerator[AsyncIterator[Utterance]]:
        """Utterances accepted for the meeting from now on, until the block exits."""
        subscription = _Subscription(self._max_queued)
        self._subscriptions[meeting_id].add(subscription)
        try:
            yield subscription
        finally:
            subscribers = self._subscriptions[meeting_id]
            subscribers.discard(subscription)
            if not subscribers:
                del self._subscriptions[meeting_id]
