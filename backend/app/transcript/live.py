"""Live push, within this process, of what happens in a meeting to whoever is watching it.

Every module that changes what the Panel shows publishes the change itself, to a `Publisher` of
its own kind of item. `main` gives them all the same `Live`, so a Panel follows one feed."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from enum import StrEnum
from typing import Protocol

from app.transcript.model import MeetingId

DEFAULT_MAX_QUEUED = 1000


class Change(StrEnum):
    """Something the Panel reads over HTTP is out of date. It carries no content: the Panel reads
    it again."""

    MATERIALS = "materials_changed"
    """Their list, or anything that draws on one: Asks, Verdicts, Artifacts."""
    ARTIFACTS = "artifacts_changed"
    CHAT = "chat_changed"


class Publisher[T](Protocol):
    """Where a module tells of its own changes, without knowing who else publishes or listens."""

    def publish(self, meeting_id: MeetingId, item: T, /) -> None: ...


class SubscriberFellBehindError(RuntimeError):
    """A subscriber stopped keeping up, so it missed items and must catch up from storage."""


class _Subscription[T]:
    def __init__(self, max_queued: int) -> None:
        self._queue = asyncio.Queue[T](max_queued)
        self._fell_behind = False

    def offer(self, item: T) -> None:
        if self._fell_behind:
            return
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self._fell_behind = True

    def __aiter__(self) -> "_Subscription[T]":
        return self

    async def __anext__(self) -> T:
        # Only a full queue can fall behind, so the flag is seen once what was queued is drained.
        if self._fell_behind and self._queue.empty():
            raise SubscriberFellBehindError("Missed items while the queue was full")
        return await self._queue.get()


class Live[T]:
    """Fans each item published for a meeting out to that meeting's current subscribers."""

    def __init__(self, *, max_queued: int = DEFAULT_MAX_QUEUED) -> None:
        self._max_queued = max_queued
        self._subscriptions: defaultdict[MeetingId, set[_Subscription[T]]] = defaultdict(set)

    def publish(self, meeting_id: MeetingId, item: T) -> None:
        for subscription in self._subscriptions.get(meeting_id, ()):
            subscription.offer(item)

    @asynccontextmanager
    async def subscribe(self, meeting_id: MeetingId) -> AsyncGenerator[AsyncIterator[T]]:
        """Items published for the meeting from now on, until the block exits."""
        subscription = _Subscription[T](self._max_queued)
        self._subscriptions[meeting_id].add(subscription)
        try:
            yield subscription
        finally:
            subscribers = self._subscriptions[meeting_id]
            subscribers.discard(subscription)
            if not subscribers:
                del self._subscriptions[meeting_id]
