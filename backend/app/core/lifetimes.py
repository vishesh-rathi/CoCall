"""Each meeting's life in this process: whether it is live or over, whether the Agent's voice or
its chat answers are muted, and the per-meeting state services keep for it.

A service hands `keep` the dict it keeps per meeting and `when_over` what it must do once a call
ends; `meetings` says when that is (`over`), and every kept dict loses the meeting at once, so no
one lists who has something to forget. Mutes live here for the meeting's life; `meetings` stores
them too, so they outlast a restart.
"""

import logging
from collections.abc import Awaitable, Callable, MutableMapping
from enum import StrEnum
from typing import Any, override
from uuid import UUID

import anyio

type OnOver = Callable[[UUID], Awaitable[None]]

log = logging.getLogger(__name__)

REMEMBERED_OVER = 1_000
"""Late questions and page reports arrive within seconds of a meeting ending, not a thousand
meetings later."""


class Mute(StrEnum):
    """What the Owner or a Delegate can mute: the Agent's voice, or its answers in chat."""

    VOICE = "voice"
    CHAT = "chat"


class MeetingLifetimes:
    def __init__(self, *, remembered_over: int = REMEMBERED_OVER) -> None:
        self._kept: list[MutableMapping[UUID, Any]] = []
        self._over: dict[UUID, None] = {}
        """The latest meetings over, in order; an insertion-ordered dict as a bounded set."""
        self._wind_downs: list[OnOver] = []
        self._remembered_over = remembered_over
        self._mutes = self.keep(dict[UUID, set[Mute]]())

    def keep[V](self, state: dict[UUID, V]) -> dict[UUID, V]:
        """A service's per-meeting dict, starting from `state`, which loses each meeting once it
        is over and ignores anything written for it afterwards (an answer winding down after
        the call ended), so nothing is left that no one would clear."""
        kept = _Kept[V](state, is_over=self.is_over)
        self._kept.append(kept)
        return kept

    def when_over(self, wind_down: OnOver) -> None:
        """`wind_down` hears of each meeting whose call ends, or that is deleted mid-call."""
        self._wind_downs.append(wind_down)

    async def over(self, meeting_id: UUID) -> None:
        """The call has ended: the meeting reads as over, what was kept for it goes, then every
        wind-down runs at once, so one never waits for another; a failure is logged and stops
        none of the others."""
        if self.is_over(meeting_id):
            return
        self._remember_over(meeting_id)
        for state in self._kept:
            state.pop(meeting_id, None)

        async def tell(wind_down: OnOver) -> None:
            try:
                await wind_down(meeting_id)
            except Exception:
                log.exception("Couldn't wind down meeting %s", meeting_id)

        async with anyio.create_task_group() as telling:
            for wind_down in self._wind_downs:
                telling.start_soon(tell, wind_down)

    def is_over(self, meeting_id: UUID) -> bool:
        """Whether the meeting ended in this process, among the latest `remembered_over`."""
        return meeting_id in self._over

    def mute(self, meeting_id: UUID, what: Mute, muted: bool) -> None:
        if muted:
            self._mutes.setdefault(meeting_id, set()).add(what)
            return
        mutes = self._mutes.get(meeting_id, set())
        mutes.discard(what)
        if not mutes:
            self._mutes.pop(meeting_id, None)

    def is_muted(self, meeting_id: UUID, what: Mute) -> bool:
        return what in self._mutes.get(meeting_id, ())

    def _remember_over(self, meeting_id: UUID) -> None:
        self._over[meeting_id] = None
        if len(self._over) > self._remembered_over:
            del self._over[next(iter(self._over))]


class _Kept[V](dict[UUID, V]):
    """A per-meeting dict that takes nothing more for a meeting that is over."""

    def __init__(self, state: dict[UUID, V], *, is_over: Callable[[UUID], bool]) -> None:
        super().__init__(state)
        self._is_over = is_over

    @override
    def __setitem__(self, meeting_id: UUID, value: V) -> None:
        if not self._is_over(meeting_id):
            super().__setitem__(meeting_id, value)

    @override
    def setdefault(self, meeting_id: UUID, default: V, /) -> V:  # pyright: ignore[reportIncompatibleMethodOverride]
        if meeting_id in self or self._is_over(meeting_id):
            return self.get(meeting_id, default)
        return super().setdefault(meeting_id, default)

    @override
    def update(self, *others: Any, **values: V) -> None:
        for meeting_id, value in dict[UUID, V](*others, **values).items():
            self[meeting_id] = value
