"""Who has the floor in a meeting with voice on: the Agent speaks only into a gap (ADR 0015).

A participant holds the floor from `SpeakingBegan` until `SpeakingPaused`. A pause is only told
once they have been quiet for `speech.model.QUESTION_PAUSE`, so when it is told they have
already been quiet that long: the floor's quiet is counted from then, not from when the news
arrived.

Each ingest connection's listener holds the floor for itself (`source`): when Recall reconnects,
the older connection winding down can't free the floor of someone speaking on the newer one.
"""

import asyncio
import contextlib
import math
from collections.abc import Callable, Hashable

from app.speech.model import loop_seconds


class Floor:
    """One meeting's floor, on the event loop's clock."""

    def __init__(
        self, *, quiet_when_told_s: float = 0.0, clock: Callable[[], float] = loop_seconds
    ) -> None:
        self._quiet_when_told_s = quiet_when_told_s
        self._clock = clock
        self._speaking: set[tuple[Hashable, str]] = set()
        self._quiet_since = -math.inf
        self._changed = asyncio.Event()

    @property
    def held(self) -> bool:
        return bool(self._speaking)

    def began(self, participant_key: str, *, source: Hashable = None) -> None:
        self._speaking.add((source, participant_key))
        self._notify()

    def paused(self, participant_key: str, *, source: Hashable = None) -> None:
        """They have been quiet for the told pause."""
        self._let_go({(source, participant_key)}, self._quiet_when_told_s)

    def lost(self, participant_key: str, *, source: Hashable = None) -> None:
        """No words can be heard from them (their transcription failed, or it was only noise):
        quiet from now."""
        self._let_go({(source, participant_key)}, 0.0)

    def clear(self, *, source: Hashable = None) -> None:
        """`source`'s audio ended: nobody it heard is speaking that we know of."""
        self._let_go({held for held in self._speaking if held[0] == source}, 0.0)

    def _let_go(self, speakers: set[tuple[Hashable, str]], quiet_for_s: float) -> None:
        if not speakers & self._speaking:
            return
        self._speaking -= speakers
        if not self._speaking:
            self._quiet_since = self._clock() - quiet_for_s
        self._notify()

    def free(self, gap_s: float) -> bool:
        """Nobody has spoken for at least `gap_s`."""
        return not self._speaking and self._clock() - self._quiet_since >= gap_s

    async def wait_free(self, gap_s: float, within_s: float) -> bool:
        """True once nobody has spoken for `gap_s`; False if that doesn't happen in `within_s`."""
        deadline = self._clock() + within_s
        while True:
            now = self._clock()
            if self.free(gap_s):
                return True
            left = deadline - now
            if left <= 0:
                return False
            wait = left if self._speaking else min(left, gap_s - (now - self._quiet_since))
            changed = self._changed
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), timeout=max(wait, 0.0))

    def _notify(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()
