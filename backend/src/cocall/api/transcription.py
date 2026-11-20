"""Where a meeting's Utterances come from and go: the one place transcription is wired together.

Each ingest connection is either raw audio for our Sarvam pipeline or Recall's own transcripts
(ADR 0005); either way every Utterance is stored, then pushed live to the Panel.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

import anyio

from cocall.recall import (
    RecallPayloadError,
    RecallTranscription,
    RecallTranscriptReader,
    parse_audio_packet,
)
from cocall.speech import MeetingSpeechReport
from cocall.speech.model import AudioChunk
from cocall.transcript.live import LiveTranscripts
from cocall.transcript.model import MeetingId, Utterance, UtteranceSink
from cocall.transcript.repository import TranscriptRepository

logger = logging.getLogger(__name__)

FINALIZE_GRACE_S = 10.0
"""How long the last Utterances may take to finalize after a call ends, even on shutdown."""

type IngestMessageHandler = Callable[[str | bytes], Awaitable[None]]
type IngestSession = Callable[[MeetingId], AbstractAsyncContextManager[IngestMessageHandler]]
"""Opens one meeting's ingest connection: a handler for each message, finished on close."""


class TranscriptionEndedError(RuntimeError):
    """The speech pipeline stopped before the meeting's audio did."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"Transcription of meeting {meeting_id} ended while audio still arrives")
        self.meeting_id = meeting_id


class Speech(Protocol):
    """What the ingest needs of `speech.SpeechPipeline`: one meeting's audio in, Utterances out."""

    async def transcribe(
        self, meeting_id: MeetingId, chunks: AsyncIterable[AudioChunk], sink: UtteranceSink
    ) -> MeetingSpeechReport: ...


class SpeechReports:
    """Each meeting's Sarvam usage, summed over its ingest connections, for this process."""

    def __init__(self) -> None:
        self._totals: dict[MeetingId, MeetingSpeechReport] = {}

    def add(self, meeting_id: MeetingId, report: MeetingSpeechReport) -> None:
        total = self._totals[meeting_id] + report if meeting_id in self._totals else report
        self._totals[meeting_id] = total
        logger.info(
            "Meeting %s so far: Sarvam billed %.1f s of audio for %.1f s of meeting (%d streams)",
            meeting_id,
            total.billed_audio.total_seconds(),
            total.meeting_length.total_seconds(),
            total.streams_opened,
        )


class StoredThenPushed:
    """Stores each Utterance, then pushes it, id and all, to the meeting's live subscribers."""

    def __init__(self, transcripts: TranscriptRepository, live: LiveTranscripts) -> None:
        self._transcripts = transcripts
        self._live = live

    async def accept(self, utterance: Utterance) -> None:
        await self._live.accept(await self._transcripts.store(utterance))


def ingest_session(
    transcription: RecallTranscription | None, speech: Speech, sink: UtteranceSink
) -> IngestSession:
    """How ingest connections are read, by the same decision that configured the bot."""
    if transcription is None:
        return _sarvam_session(speech, sink, SpeechReports())
    return _recall_session(sink)


def _sarvam_session(speech: Speech, sink: UtteranceSink, reports: SpeechReports) -> IngestSession:
    @asynccontextmanager
    async def session(meeting_id: MeetingId) -> AsyncGenerator[IngestMessageHandler]:
        chunks = asyncio.Queue[AudioChunk | None]()

        async def audio() -> AsyncGenerator[AudioChunk]:
            while (chunk := await chunks.get()) is not None:
                yield chunk

        transcribing = asyncio.create_task(speech.transcribe(meeting_id, audio(), sink))

        async def handle(message: str | bytes) -> None:
            if transcribing.done():
                transcribing.result()
                raise TranscriptionEndedError(meeting_id)
            try:
                chunks.put_nowait(parse_audio_packet(message))
            except RecallPayloadError:
                # One bad packet shouldn't end the meeting's audio stream.
                logger.exception("Dropped an unrecognised Recall audio packet")

        try:
            yield handle
        finally:
            # Ending the audio, rather than cancelling, lets the pipeline deliver the last finals.
            chunks.put_nowait(None)
            with anyio.move_on_after(FINALIZE_GRACE_S, shield=True) as grace:
                reports.add(meeting_id, await transcribing)
            if grace.cancelled_caught:
                logger.warning("Gave up on the last Utterances of meeting %s", meeting_id)

    return session


def _recall_session(sink: UtteranceSink) -> IngestSession:
    @asynccontextmanager
    async def session(meeting_id: MeetingId) -> AsyncGenerator[IngestMessageHandler]:
        reader = RecallTranscriptReader(meeting_id)

        async def handle(message: str | bytes) -> None:
            try:
                utterance = reader.read(message)
            except RecallPayloadError:
                logger.exception("Dropped an unrecognised Recall transcript event")
                return
            if utterance is not None:
                await sink.accept(utterance)

        yield handle

    return session
