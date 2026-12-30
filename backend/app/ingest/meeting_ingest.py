"""A meeting's realtime stream from the bridge in; its Utterances recorded and its chat relayed.

Each ingest connection is either raw audio for our own pipeline or the bridge's own transcripts
(ADR 0005). Either way every Utterance goes to the `Recorder`; the meeting's chat arrives on the
same connection.

Voice (ADR 0015) works only on our own pipeline: the pipeline tells a meeting's Wake Phrase
listener what is said as it is said (`speech.Listen`). The bridge's transcripts arrive whole and
late, so a meeting read through them has no voice.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Protocol

import anyio
import anyio.abc

from app.bridge import BridgeMessages, ChatMessage, UnreadableMessageError
from app.core.background import in_background
from app.core.lifetimes import MeetingLifetimes
from app.ingest.recorder import Recorder
from app.speech import Keyterms, MeetingSpeechReport
from app.speech.model import AudioChunk
from app.transcript.model import MeetingId, UtteranceSink

log = logging.getLogger(__name__)

type MessageHandler = Callable[[str | bytes], Awaitable[None]]


class TranscriptionEndedError(RuntimeError):
    """The speech pipeline stopped before the meeting's audio did."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"Transcription of meeting {meeting_id} ended while audio still arrives")


class IngestSupersededError(RuntimeError):
    """A newer ingest connection for the same meeting took over (the bridge reconnected)."""


@dataclass(frozen=True, slots=True)
class IngestLimits:
    queue_chunks: int = 2_000
    """Packets waiting for the pipeline; past this the connection waits (back-pressure)."""
    finalize_grace_s: float = 15.0
    """How long the last Utterances may take to finalize after a connection ends; longer than
    the recogniser's reply timeout."""


class Speech(Protocol):
    """What ingest needs of `speech.SpeechPipeline`: one meeting's audio in, Utterances out."""

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport: ...


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(eq=False, slots=True)
class MeetingIngest:
    """Reads ingest connections as `messages` says: audio for our own `speech`, or the bridge's
    own transcripts.

    `answer_chat` (Invocations) runs in `background`, so it never holds up the Transcript, and
    its failure is logged without touching anything else.
    """

    messages: BridgeMessages
    speech: Speech
    recorder: Recorder
    keyterms: Callable[[MeetingId], Awaitable[Sequence[str]]]
    answer_chat: Callable[[MeetingId, ChatMessage], Awaitable[None]]
    background: anyio.abc.TaskGroup
    lifetimes: MeetingLifetimes
    limits: IngestLimits = IngestLimits()
    clock: Callable[[], datetime] = _now
    _current: dict[MeetingId, object] = field(default_factory=dict[MeetingId, object])
    """Each meeting's live connection: only the newest one is read."""
    _lost_at: dict[MeetingId, datetime] = field(init=False)
    """When each meeting's last connection closed."""
    _started_at: datetime = field(init=False)

    def __post_init__(self) -> None:
        self._lost_at = self.lifetimes.keep(dict[MeetingId, datetime]())
        self._started_at = self.clock()

    def hearing(self, meeting_id: MeetingId, in_call_since: datetime | None) -> bool:
        """Whether a meeting the Agent has been in the call of since then is being heard, or may
        be again: False once the bridge must have given up reconnecting, for the rest of the
        call."""
        if meeting_id in self._current:
            return True
        # After a restart the bridge may only now be finding the backend back.
        quiet_since = self._lost_at.get(meeting_id) or max(
            self._started_at, in_call_since or self._started_at
        )
        return self.clock() - quiet_since < self.messages.reconnects_within

    def live(self) -> bool:
        """Whether any meeting's audio is coming in now."""
        return bool(self._current)

    @asynccontextmanager
    async def connection(self, meeting_id: MeetingId) -> AsyncGenerator[MessageHandler]:
        """A handler for each message of one ingest connection; the audio ends on exit.

        A meeting is read through one connection at a time: when the bridge reconnects, the new
        connection takes over, and the old one's handler raises IngestSupersededError at its
        next message, so speech is never transcribed (and billed) twice.
        """
        generation = object()
        if meeting_id in self._current:
            log.warning("A new ingest connection for meeting %s takes over", meeting_id)
        self._current[meeting_id] = generation

        def superseded() -> bool:
            return self._current.get(meeting_id) is not generation

        try:
            if self.messages.transcribes:
                yield self._transcript_connection(meeting_id, superseded)
            else:
                async with self._audio_connection(meeting_id, superseded) as handle:
                    yield handle
        finally:
            if not superseded():
                del self._current[meeting_id]
                self._lost_at[meeting_id] = self.clock()

    @asynccontextmanager
    async def _audio_connection(
        self, meeting_id: MeetingId, superseded: Callable[[], bool]
    ) -> AsyncGenerator[MessageHandler]:
        # Bounded: when the pipeline falls behind, the connection waits (back-pressure).
        chunks = asyncio.Queue[AudioChunk | None](self.limits.queue_chunks)

        async def audio() -> AsyncGenerator[AudioChunk]:
            while (chunk := await chunks.get()) is not None:
                yield chunk

        transcribing = asyncio.create_task(
            self.speech.transcribe(
                meeting_id, audio(), self.recorder, keyterms=partial(self.keyterms, meeting_id)
            )
        )

        async def handle(message: str | bytes) -> None:
            if superseded():
                raise IngestSupersededError(meeting_id)
            if transcribing.done():
                transcribing.result()
                raise TranscriptionEndedError(meeting_id)
            try:
                chunk = self.messages.audio(message)
            except UnreadableMessageError:
                self._relay_chat_or_log(meeting_id, message)
                return
            await queued(chunk)

        async def queued(chunk: AudioChunk) -> None:
            """Wait for room, unless transcription ends first: nothing would ever make room."""
            if not chunks.full():
                chunks.put_nowait(chunk)
                return
            put = asyncio.ensure_future(chunks.put(chunk))
            try:
                await asyncio.wait({put, transcribing}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                put.cancel()
            if not put.done() or put.cancelled():
                transcribing.result()
                raise TranscriptionEndedError(meeting_id)

        try:
            yield handle
        finally:
            # Ending the audio, rather than cancelling, lets the pipeline deliver the last finals.
            with anyio.move_on_after(self.limits.finalize_grace_s, shield=True) as grace:
                if not transcribing.done():
                    await chunks.put(None)
                await asyncio.wait([transcribing])
            if grace.cancelled_caught:
                transcribing.cancel()
                await asyncio.wait([transcribing])
                log.warning("Gave up on the last Utterances of meeting %s", meeting_id)
            elif not transcribing.cancelled() and (error := transcribing.exception()):
                log.error("Transcription of meeting %s failed", meeting_id, exc_info=error)

    def _transcript_connection(
        self, meeting_id: MeetingId, superseded: Callable[[], bool]
    ) -> MessageHandler:
        reader = self.messages.transcript_reader(meeting_id)

        async def handle(message: str | bytes) -> None:
            if superseded():
                raise IngestSupersededError(meeting_id)
            try:
                utterance = reader.read(message)
            except UnreadableMessageError:
                self._relay_chat_or_log(meeting_id, message)
                return
            if utterance is not None:
                await self.recorder.accept(utterance)

        return handle

    def _relay_chat_or_log(self, meeting_id: MeetingId, message: str | bytes) -> None:
        """Chat is the rarer event, so it is tried second; anything else is one bad message,
        which mustn't end the meeting's stream."""
        try:
            chat = self.messages.chat(message)
        except UnreadableMessageError as error:
            log.warning("Dropped an unrecognised message for meeting %s: %s", meeting_id, error)
            return
        in_background(self.background, self.answer_chat, meeting_id, chat)
