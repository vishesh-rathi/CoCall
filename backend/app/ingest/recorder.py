"""Recording an Utterance, the one way every Utterance reaches the Transcript: whether Sarvam or
Recall transcribed it, or it is the Agent's own spoken answer."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import anyio
import anyio.abc

from app.core.background import in_background
from app.core.db import MeetingGoneError
from app.transcript.code_mixing import Transliterator, in_both_scripts
from app.transcript.live import Publisher
from app.transcript.model import Utterance
from app.transcript.repository import TranscriptRepository

log = logging.getLogger(__name__)

_STORE_BACKOFF_S = 0.5
"""The first wait before storing an Utterance again; it doubles each try."""


@dataclass(frozen=True, slots=True)
class Recorder:
    """An `UtteranceSink`. `check` (the Verifier) runs in `background`, so it never holds up the
    Transcript, and its failure is logged without touching anything else."""

    transliterator: Transliterator
    transcripts: TranscriptRepository
    feed: Publisher[Utterance]
    check: Callable[[Utterance], Awaitable[object]]
    background: anyio.abc.TaskGroup
    store_attempts: int = 3
    """Tries at storing an Utterance through a database hiccup before it is dropped."""

    async def accept(self, utterance: Utterance) -> None:
        """Record one finalized Utterance: in both scripts, stored, pushed live, then checked.

        Never raises: storing is retried through a database hiccup, then the Utterance is
        dropped and logged, so one bad moment never ends the meeting's transcription.
        """
        utterance = await in_both_scripts(utterance, self.transliterator)
        stored = await self._stored(utterance)
        if stored is None:
            return
        self.feed.publish(stored.meeting_id, stored)
        in_background(self.background, self.check, stored)

    async def _stored(self, utterance: Utterance) -> Utterance | None:
        attempts = self.store_attempts
        for attempt in range(1, attempts + 1):
            try:
                return await self.transcripts.store(utterance)
            except MeetingGoneError:
                # The Owner deleted the meeting mid-call; its remaining speech has nowhere to go.
                log.info("Dropped an Utterance for deleted meeting %s", utterance.meeting_id)
                return None
            except Exception:
                if attempt == attempts:
                    log.exception(
                        "Couldn't store an Utterance by participant %s in meeting %s "
                        "after %d tries",
                        utterance.participant.key,
                        utterance.meeting_id,
                        attempts,
                    )
                    return None
                log.warning("Couldn't store an Utterance; trying again", exc_info=True)
                await anyio.sleep(_STORE_BACKOFF_S * 2 ** (attempt - 1))
        return None
