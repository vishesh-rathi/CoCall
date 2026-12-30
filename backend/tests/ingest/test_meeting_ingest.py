"""MeetingIngest at its interface: messages in; Utterances stored, pushed, checked; chat relayed."""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
import pytest

from app.bridge import ChatMessage
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes
from app.ingest import (
    IngestLimits,
    IngestSupersededError,
    MeetingIngest,
    Recorder,
    Speech,
    TranscriptionEndedError,
)
from app.meetings import MeetingRepository
from app.recall import RecallMessages, RecallTranscription
from app.speech import Keyterms, MeetingSpeechReport, StreamTiming
from app.speech.model import AudioChunk
from app.transcript.live import Live
from app.transcript.model import MeetingId, Utterance, UtteranceSink
from app.transcript.repository import TranscriptRepository
from tests.conftest import create_meeting
from tests.fakes.speech import EchoSpeech
from tests.fakes.transliterator import FakeTransliterator
from tests.recall.packets import audio_packet, chat_packet, speech_on_packet, transcript_packet

NO_REPORT = MeetingSpeechReport(timedelta(), timedelta(), 0)


class StoppingSpeech:
    """Stops transcribing at once, either returning or failing."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport:
        if self.error is not None:
            raise self.error
        return NO_REPORT


class UnreadingFailingSpeech:
    """Reads no audio, then fails: the queue stays full when it goes."""

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport:
        await asyncio.sleep(0.05)
        raise RuntimeError("Sarvam key revoked")


class NeverFinishingSpeech:
    """Ignores the end of the audio, as a Sarvam stream that never sends its last final."""

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport:
        await asyncio.Event().wait()
        return NO_REPORT


@dataclass
class Recorded:
    """What the ingest did, in the order it did it."""

    events: list[str] = field(default_factory=list[str])
    checked: list[Utterance] = field(default_factory=list[Utterance])
    chat: list[tuple[MeetingId, ChatMessage]] = field(
        default_factory=list[tuple[MeetingId, ChatMessage]]
    )
    check_fails: bool = False
    chat_fails: bool = False

    async def check(self, utterance: Utterance) -> None:
        self.events.append(f"checked {utterance.text}")
        self.checked.append(utterance)
        if self.check_fails:
            raise RuntimeError("Verifier exploded")

    async def answer_chat(self, meeting_id: MeetingId, message: ChatMessage) -> None:
        self.chat.append((meeting_id, message))
        if self.chat_fails:
            raise RuntimeError("database gone")

    async def keyterms(self, meeting_id: MeetingId) -> Sequence[str]:
        self.events.append(f"keyterms {meeting_id}")
        return ["Saaras"]


def _utc_now() -> datetime:
    return datetime.now(UTC)


LIMITS = IngestLimits(queue_chunks=100, finalize_grace_s=10)


@asynccontextmanager
async def ingest(
    session_factory: SessionFactory,
    speech: Speech,
    recorded: Recorded,
    *,
    transcription: RecallTranscription | None = None,
    transliterator: FakeTransliterator | None = None,
    limits: IngestLimits = LIMITS,
    clock: Callable[[], datetime] | None = None,
) -> AsyncGenerator[tuple[MeetingIngest, Live[Utterance]]]:
    live = Live[Utterance]()
    async with anyio.create_task_group() as background:
        yield (
            MeetingIngest(
                messages=RecallMessages(transcription),
                speech=speech,
                recorder=Recorder(
                    transliterator or FakeTransliterator(),
                    TranscriptRepository(session_factory),
                    live,
                    recorded.check,
                    background,
                    store_attempts=2,
                ),
                keyterms=recorded.keyterms,
                answer_chat=recorded.answer_chat,
                background=background,
                lifetimes=MeetingLifetimes(),
                limits=limits,
                clock=clock or _utc_now,
            ),
            live,
        )


async def settle() -> None:
    """Let background tasks started so far run to completion."""
    for _ in range(20):
        await asyncio.sleep(0)


async def test_each_utterance_is_given_code_mixed_text_stored_pushed_then_checked(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded()
    latin = FakeTransliterator({"नमस्ते": "Namastey"})
    async with ingest(session_factory, EchoSpeech("hi-IN"), recorded, transliterator=latin) as (
        ingest_,
        live,
    ):
        async with live.subscribe(meeting.id) as pushed:
            async with ingest_.connection(meeting.id) as handle:
                await handle(audio_packet(name="Asha", pcm="नमस्ते".encode()))
                await handle(audio_packet(participant_id=2, name="Ravi", pcm=b"Hello!"))
            first, second = await anext(pushed), await anext(pushed)
        await settle()

    stored = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert [(u.participant.name, u.text, u.code_mixed_text) for u in stored] == [
        ("Asha", "नमस्ते", "Namastey"),
        ("Ravi", "Hello!", "Hello!"),
    ]
    assert [first.id, second.id] == [u.id for u in stored]
    assert recorded.checked == [first, second]
    assert all(u.id is not None for u in recorded.checked)


async def test_a_failed_transliteration_still_stores_the_utterance(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    async with (
        ingest(
            session_factory,
            EchoSpeech("hi-IN"),
            Recorded(),
            transliterator=FakeTransliterator(fails=True),
        ) as (
            ingest_,
            _,
        ),
        ingest_.connection(meeting.id) as handle,
    ):
        await handle(audio_packet(pcm="नमस्ते".encode()))

    [stored] = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert (stored.text, stored.code_mixed_text) == ("नमस्ते", None)


async def test_keyterms_are_those_of_this_meeting(session_factory: SessionFactory) -> None:
    meeting = await create_meeting(session_factory)
    speech, recorded = EchoSpeech("hi-IN"), Recorded()
    async with (
        ingest(session_factory, speech, recorded) as (ingest_, _),
        ingest_.connection(meeting.id) as handle,
    ):
        await handle(audio_packet())

    assert speech.keyterms == [["Saaras"]]
    assert f"keyterms {meeting.id}" in recorded.events


@pytest.mark.parametrize("permanent", [False, True])
async def test_utterances_of_a_meeting_deleted_mid_call_are_dropped_unpushed_and_unchecked(
    permanent: bool, session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    meeting = await create_meeting(session_factory)
    repository = MeetingRepository(session_factory)
    if permanent:
        await repository.delete(meeting.id)
    else:
        await repository.mark_deleted(meeting.id, by="owner@example.org")
    recorded = Recorded()
    caplog.set_level(logging.INFO)
    async with (
        ingest(session_factory, EchoSpeech("hi-IN"), recorded) as (ingest_, live),
        live.subscribe(meeting.id) as pushed,
        ingest_.connection(meeting.id) as handle,
    ):
        await handle(audio_packet(pcm=b"Anyone there"))
        await settle()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(anext(pushed), timeout=0.05)

    assert recorded.checked == []
    assert "deleted meeting" in caplog.text


async def test_a_failing_check_or_chat_answer_does_not_stop_other_background_work(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded(check_fails=True, chat_fails=True)
    still_running = anyio.Event()
    async with ingest(session_factory, EchoSpeech("hi-IN"), recorded) as (ingest_, _):
        ingest_.background.start_soon(still_running.wait)
        async with ingest_.connection(meeting.id) as handle:
            await handle(chat_packet("@CoCall price?"))
            await handle(audio_packet(pcm=b"first!"))
            await handle(audio_packet(pcm=b"second"))
        await settle()
        assert not ingest_.background.cancel_scope.cancel_called
        still_running.set()

    assert [u.text for u in recorded.checked] == ["first!", "second"]
    assert len(recorded.chat) == 1
    assert caplog.text.count("Background work") == caplog.text.count(" failed") == 3


async def test_chat_is_relayed_beside_audio_and_garbage_is_logged_and_skipped(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded()
    async with ingest(session_factory, EchoSpeech("hi-IN"), recorded) as (ingest_, _):
        async with ingest_.connection(meeting.id) as handle:
            await handle("not json")
            await handle(b"\x00\x01")
            await handle(chat_packet("@CoCall what did we agree?", name="Ben"))
            await handle(audio_packet(pcm=b"still transcribing"))
        await settle()

    [(meeting_id, message)] = recorded.chat
    assert (meeting_id, message.sender.name, message.text) == (
        meeting.id,
        "Ben",
        "@CoCall what did we agree?",
    )
    assert [u.text for u in recorded.checked] == ["still transcribing"]
    assert caplog.text.count("Dropped an unrecognised message") == 2


async def test_a_message_after_transcription_ended_ends_the_connection(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    async with ingest(session_factory, StoppingSpeech(), Recorded()) as (ingest_, _):
        with pytest.raises(TranscriptionEndedError):
            async with ingest_.connection(meeting.id) as handle:
                await settle()
                await handle(audio_packet())


async def test_a_message_after_transcription_failed_raises_the_pipelines_error(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    failure = RuntimeError("Sarvam key revoked")
    async with ingest(session_factory, StoppingSpeech(failure), Recorded()) as (ingest_, _):
        with pytest.raises(RuntimeError, match="Sarvam key revoked"):
            async with ingest_.connection(meeting.id) as handle:
                await settle()
                await handle(audio_packet())


async def test_a_pipeline_failing_while_the_queue_is_full_ends_the_connection_not_hangs_it(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    full_at_once = IngestLimits(queue_chunks=1, finalize_grace_s=0.05)
    async with ingest(
        session_factory, UnreadingFailingSpeech(), Recorded(), limits=full_at_once
    ) as (ingest_, _):
        with anyio.fail_after(2), pytest.raises(RuntimeError, match="Sarvam key revoked"):
            async with ingest_.connection(meeting.id) as handle:
                await handle(audio_packet())
                await handle(audio_packet())


async def test_the_last_utterances_get_a_bounded_grace_period(
    session_factory: SessionFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    meeting = await create_meeting(session_factory)
    brief = IngestLimits(queue_chunks=100, finalize_grace_s=0.05)
    async with ingest(session_factory, NeverFinishingSpeech(), Recorded(), limits=brief) as (
        ingest_,
        _,
    ):
        with anyio.fail_after(2):
            async with ingest_.connection(meeting.id) as handle:
                await handle(audio_packet())

    assert f"Gave up on the last Utterances of meeting {meeting.id}" in caplog.text


async def test_with_recall_transcription_recalls_transcripts_are_recorded_and_chat_relayed(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded()
    async with ingest(
        session_factory, EchoSpeech("hi-IN"), recorded, transcription=RecallTranscription()
    ) as (ingest_, _):
        async with ingest_.connection(meeting.id) as handle:
            await handle(speech_on_packet(absolute="2026-11-20T10:00:05Z", relative=5.0))
            await handle(transcript_packet(words=[("Haan", 5.0, 5.4), ("ji", 5.5, 5.8)]))
            await handle(audio_packet(pcm=b"raw audio is not read in this mode"))
            await handle(chat_packet("@CoCall hi"))
        await settle()

    [stored] = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert (stored.participant.name, stored.text) == ("Asha", "Haan ji")
    assert [u.text for u in recorded.checked] == ["Haan ji"]
    assert [m.text for _, m in recorded.chat] == ["@CoCall hi"]


class FlakyTranscripts(TranscriptRepository):
    """Fails its first `failures` stores, as a database connection dropped mid-call."""

    def __init__(self, session_factory: SessionFactory, failures: int = 1) -> None:
        super().__init__(session_factory)
        self.failures_left = failures

    async def store(self, utterance: Utterance) -> Utterance:
        if self.failures_left:
            self.failures_left -= 1
            raise ConnectionResetError("connection to the database was lost")
        return await super().store(utterance)


@asynccontextmanager
async def flaky_ingest(
    session_factory: SessionFactory, recorded: Recorded, *, failures: int
) -> AsyncGenerator[tuple[MeetingIngest, Live[Utterance]]]:
    """An ingest whose first `failures` stores fail; it tries each Utterance twice."""
    live = Live[Utterance]()
    async with anyio.create_task_group() as background:
        yield (
            MeetingIngest(
                messages=RecallMessages(),
                speech=EchoSpeech("hi-IN"),
                recorder=Recorder(
                    FakeTransliterator(),
                    FlakyTranscripts(session_factory, failures),
                    live,
                    recorded.check,
                    background,
                    store_attempts=2,
                ),
                keyterms=recorded.keyterms,
                answer_chat=recorded.answer_chat,
                background=background,
                lifetimes=MeetingLifetimes(),
                limits=LIMITS,
            ),
            live,
        )


async def test_an_utterance_is_stored_through_a_database_hiccup(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded()
    async with (
        flaky_ingest(session_factory, recorded, failures=1) as (ingest_, _),
        ingest_.connection(meeting.id) as handle,
    ):
        await handle(audio_packet(name="Asha", pcm=b"Pricing is final"))

    [stored] = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert stored.text == "Pricing is final"
    assert [u.text for u in recorded.checked] == ["Pricing is final"]


async def test_an_utterance_that_cant_be_stored_after_every_try_is_dropped_and_the_next_lands(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    meeting = await create_meeting(session_factory)
    recorded = Recorded()
    async with flaky_ingest(session_factory, recorded, failures=2) as (ingest_, live):
        async with live.subscribe(meeting.id) as pushed, ingest_.connection(meeting.id) as handle:
            await handle(audio_packet(name="Asha", pcm=b"Lost to the database"))
            await handle(audio_packet(name="Asha", pcm=b"Pricing is final"))
            first_pushed = await asyncio.wait_for(anext(pushed), 5)
        await settle()

    stored = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert [u.text for u in stored] == ["Pricing is final"]
    assert first_pushed.text == "Pricing is final"
    assert [u.text for u in recorded.checked] == ["Pricing is final"]
    assert "Couldn't store an Utterance by participant " in caplog.text


async def test_a_newer_connection_for_the_meeting_takes_over_from_the_older_one(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    async with ingest(session_factory, EchoSpeech("hi-IN"), Recorded()) as (ingest_, _):
        with pytest.raises(IngestSupersededError):
            async with (
                ingest_.connection(meeting.id) as old,
                ingest_.connection(meeting.id) as new,
            ):
                await new(audio_packet(pcm=b"New connection"))
                await old(audio_packet(pcm=b"Old connection"))
        await settle()

    stored = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert [u.text for u in stored] == ["New connection"]


@pytest.mark.parametrize("transcription", [None, RecallTranscription()], ids=["sarvam", "recall"])
async def test_the_old_connection_closing_late_leaves_the_new_one_reading(
    session_factory: SessionFactory, transcription: RecallTranscription | None
) -> None:
    """Recall reconnects, and the old connection only closes after the new one is live."""
    meeting = await create_meeting(session_factory)
    async with ingest(session_factory, EchoSpeech(), Recorded(), transcription=transcription) as (
        ingest_,
        _,
    ):
        async with AsyncExitStack() as old_connection:
            await old_connection.enter_async_context(ingest_.connection(meeting.id))
            async with ingest_.connection(meeting.id) as new:
                await old_connection.aclose()
                await new(speech_on_packet(absolute="2026-11-20T10:00:05Z", relative=5.0))
                await new(transcript_packet(words=[("Still", 5.0, 5.4), ("here", 5.5, 5.8)]))
                await new(audio_packet(pcm=b"Still here"))
                await new(audio_packet(pcm=b"Still here"))
        await settle()

    stored = (await TranscriptRepository(session_factory).transcript(meeting.id)).utterances
    assert {u.text for u in stored} == {"Still here"}


def test_the_last_utterances_get_longer_than_sarvam_may_take_to_reply() -> None:
    assert IngestLimits().finalize_grace_s > StreamTiming().reply_timeout_s


async def test_a_meeting_is_no_longer_heard_once_recall_stops_reconnecting(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    call_started = now - timedelta(hours=1)

    async with ingest(session_factory, EchoSpeech(), Recorded(), clock=lambda: now) as (it, _):
        assert it.hearing(meeting.id, call_started)  # just restarted: Recall may be reconnecting
        now += timedelta(seconds=99)
        assert it.hearing(meeting.id, call_started)
        now += timedelta(seconds=2)
        assert not it.hearing(meeting.id, call_started)

        async with it.connection(meeting.id):
            assert it.hearing(meeting.id, call_started)
            now += timedelta(hours=1)
            assert it.hearing(meeting.id, call_started)

        assert it.hearing(meeting.id, call_started)
        now += timedelta(seconds=101)
        assert not it.hearing(meeting.id, call_started)


async def test_a_call_just_joined_is_given_time_to_connect(session_factory: SessionFactory) -> None:
    meeting = await create_meeting(session_factory)
    now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    async with ingest(session_factory, EchoSpeech(), Recorded(), clock=lambda: now) as (it, _):
        now += timedelta(hours=2)
        assert it.hearing(meeting.id, now)
        assert not it.hearing(meeting.id, now - timedelta(seconds=101))
