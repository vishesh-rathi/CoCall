"""Spoken answers (ADR 0015, ticket 34): a question asked aloud, answered aloud.

Three steps run at once, a sentence at a time, so speech starts with the first one: the model
writes (`answers.Answers.spoken`, for everyone in the call), Bulbul speaks each finished sentence,
and the page plays what Bulbul has said, once nobody in the call is speaking.

- A meeting speaks one answer at a time. One that queued too long, or that nobody left a gap for,
  goes to chat instead.
- Nothing plays before an answer but "Let me look that up online.", as a lookup takes seconds.
- Failing before any audio, the Agent apologises aloud and posts what it wrote; failing
  mid-answer, it posts the rest.
- Whoever speaks over the Agent may stop it for good (ticket 35, `voice.interruptions`), as does a
  mute (ticket 36), the asker taking the question back or going on with it, or the call's end.
- What the page reports as heard, the last segment trimmed to the word, is stored as the Agent's
  Utterance, ending in "—" when it was cut off.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from typing import Any, Protocol

from app.bridge import CHAT_LIMIT
from app.core import tracing
from app.core.chat import TOO_MANY_QUESTIONS, SpokenReply, addressed_to, fit_chat
from app.core.lifetimes import MeetingLifetimes, Mute
from app.core.rate_limit import RateLimiter
from app.speech.model import BYTES_PER_SAMPLE, SAMPLE_RATE_HZ, VoiceSignal, loop_seconds
from app.transcript.model import MeetingId, Participant, Utterance
from app.voice.floor import Floor
from app.voice.giving_way import GivingWay
from app.voice.interruptions import (
    DEFAULT_INTERRUPTION_TIMING,
    Interruption,
    InterruptionTiming,
    StopReason,
)
from app.voice.listening import Listening, VoiceInvocation
from app.voice.names import spoken_name
from app.voice.page import Control, PageReport, VoicePages, VoiceState
from app.voice.phrases import Phrases, phrase_language
from app.voice.speakable import spoken_sentences

log = logging.getLogger(__name__)

AGENT = Participant(key="cocall-agent", name="CoCall")
"""Who the Agent's own Utterances are by."""
ANSWERED_IN_CHAT = "(answered here so I don't talk over anyone)"
ANSWERED_IN_CHAT_WHILE_BUSY = "(answered here: I was still answering someone else)"
ANSWERED_IN_CHAT_WHEN_CUT_OFF = "(in full here: I was cut off by another question)"
_CUT_OFF_BY = frozenset(
    {
        StopReason.NEW_QUESTION,
        StopReason.SPEECH,
        StopReason.TOO_LONG,
        StopReason.UNDECIDED,
        StopReason.FLOOR_TAKEN,
    }
)
"""How someone's question may first be heard over an answer: only its whole text tells that it is
one ("One more thing. CoCall, …")."""
_CUT_OFF_WITHIN_S = 30.0
"""How soon after an answer stopped the question that cut it off comes: a question's longest and
the wait after the Wake Phrase alone, and some."""
_REST_WRITTEN_WITHIN_S = 20.0
"""How long an answer that was cut off may take to be written to its end."""
_HEARD_GRACE_S = 2.0
"""Beyond the audio still to play, how long to wait for the page to say it was heard."""
_STOP_REPORT_S = 1.0
"""After a stop, how long to wait for the page to say how far it got."""
CUT_OFF = "—"
"""Ends the Transcript's record of an answer that was cut off."""


@dataclass(frozen=True, slots=True)
class AnswerTiming:
    max_chars: int = 400
    """A spoken answer is cut at the last sentence that fits in this many characters."""
    floor_gap_s: float = 0.3
    """The Agent starts speaking only once nobody has spoken for this long."""
    floor_wait_s: float = 6.0
    """If someone keeps talking this long while an answer is ready, it goes to chat instead."""
    queue_max_s: float = 20.0
    """A spoken question waiting behind another answer is answered in chat after this long."""
    interruptions: InterruptionTiming = DEFAULT_INTERRUPTION_TIMING


DEFAULT_ANSWER_TIMING = AnswerTiming()


class SpokenAnswers(Protocol):
    """`answers.Answers`."""

    async def get_ready(self, meeting_id: MeetingId) -> None:
        """Called when the Agent's voice is up in the call, before anyone asks. Never raises."""
        ...

    async def spoken(
        self,
        meeting_id: MeetingId,
        question: str,
        *,
        asked_by: str,
        asker: str | None = None,
        language: str | None,
        max_chars: int,
        on_searching: Callable[[], Awaitable[None]] | None = None,
    ) -> SpokenReply:
        """`asker` is the asker's participant key; `on_searching` is told when the answer looks
        something up on the web first."""
        ...


class Frame(Protocol):
    @property
    def pcm(self) -> bytes: ...


class SpeechStream(Protocol):
    """`sarvam.tts.TtsStream`."""

    def speak(self, segment_id: str, text: str) -> AsyncIterator[Frame]: ...


class Synthesis(Protocol):
    """`sarvam.tts.TtsPool`."""

    def stream(
        self, meeting_id: MeetingId, language: str | None
    ) -> AbstractAsyncContextManager[SpeechStream]: ...

    def keep_warm(self, meeting_id: MeetingId, language: str | None) -> None: ...

    async def synthesize(self, language: str | None, text: str) -> bytes: ...

    async def release(self, meeting_id: MeetingId) -> None: ...

    async def aclose(self) -> None:
        """The process is ending."""
        ...


class MeetingChat(Protocol):
    """`meetings.Meetings`."""

    async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None: ...


type Record = Callable[[Utterance], Awaitable[None]]
"""Stores the Agent's Utterance in the Transcript."""


@dataclass(slots=True)
class _Segment:
    number: int
    text: str
    sent: int = 0
    """Samples sent to the page."""
    sent_all: bool = False
    heard: int = 0
    """Samples the page reports played."""
    started_at: datetime | None = None

    @property
    def heard_all(self) -> bool:
        return self.heard >= self.sent


@dataclass(slots=True)
class _Playback:
    """What the page was sent for one answer, and what it reports hearing."""

    segments: dict[int, _Segment] = field(default_factory=dict[int, _Segment])
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    first_heard_at: float | None = None
    last_heard_at: datetime | None = None
    silenced_at: float | None = None
    """When the page last said it had gone quiet (paused or stopped), on the loop's clock."""
    stop_reported: bool = False

    def report(self, report: PageReport, now: datetime) -> None:
        if report.kind in ("paused", "stopped"):
            self.silenced_at = loop_seconds()
            self.stop_reported = self.stop_reported or report.kind == "stopped"
            self.changed.set()
        segment = self.segments.get(report.segment) if report.segment is not None else None
        if segment is None:
            return
        if report.kind == "playing" and segment.started_at is None:
            segment.started_at = now
            if self.first_heard_at is None:
                self.first_heard_at = loop_seconds()
        if report.kind in ("drained", "paused", "stopped") and report.samples is not None:
            segment.heard = max(segment.heard, report.samples)
            self.last_heard_at = now
        self.changed.set()


@dataclass(slots=True)
class _MeetingVoice:
    turn: asyncio.Lock = field(default_factory=asyncio.Lock)
    """Held while an answer is spoken: one at a time."""
    mute_count: int = 0
    """A mute drops queued questions, even if the host unmutes before they finish."""
    waiting: list["_Waiting"] = field(default_factory=list["_Waiting"])
    """Every question being answered or queued."""
    last_segment: int = 0
    speaking: "_Answer | None" = None
    """The answer being spoken."""
    spoken: list["_Answer"] = field(default_factory=list["_Answer"])
    """The answer being spoken, after any a question may yet turn out to have cut off."""
    disclaimed: bool = False
    """The AI disclaimer has been said after an answer in this meeting (ADR 0016)."""

    def next_segment(self) -> int:
        self.last_segment += 1
        return self.last_segment


@dataclass(eq=False, slots=True)
class _Waiting:
    """A question whose answer hasn't been given in full."""

    asker_key: str
    asker_name: str
    withdrawn: bool = False
    among: dict[str, str] = field(default_factory=dict[str, str])
    """Everyone else who had a question open at the same time, by key: their names. With any, the
    answer says whose it is."""
    giving_way: GivingWay | None = None
    """Its answer's, once its turn has come."""


class _Step(Enum):
    SEARCHING = auto()
    """The answer is looking something up on the web before it is written."""
    SEGMENT_SAID = auto()
    """Bulbul has said all of the current segment."""
    DONE = auto()
    """Every sentence is said."""
    FAILED = auto()
    """Bulbul failed; nothing more will come."""


type _Item = _Segment | bytes | _Step
"""What Bulbul does, in order: a segment starts, its audio, and the steps between."""


@dataclass(frozen=True, slots=True)
class _Parts:
    answers: SpokenAnswers
    tts: Synthesis
    pages: VoicePages
    chat: MeetingChat
    record: Record
    phrases: Phrases
    timing: AnswerTiming
    now: Callable[[], datetime]
    resting: Callable[[MeetingId], VoiceState]

    async def reply_to(
        self,
        invocation: VoiceInvocation,
        on_searching: Callable[[], Awaitable[None]] | None = None,
    ) -> SpokenReply:
        return await self.answers.spoken(
            invocation.meeting_id,
            invocation.question,
            asked_by=invocation.participant.name,
            asker=invocation.participant.key,
            language=invocation.language,
            max_chars=self.timing.max_chars,
            on_searching=on_searching,
        )


class VoiceAnswers:
    def __init__(
        self,
        *,
        answers: SpokenAnswers,
        tts: Synthesis,
        pages: VoicePages,
        chat: MeetingChat,
        record: Record,
        floor: Callable[[MeetingId], Floor],
        phrases: Phrases,
        per_meeting: RateLimiter,
        notices: RateLimiter | None = None,
        timing: AnswerTiming = DEFAULT_ANSWER_TIMING,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        lifetimes: MeetingLifetimes,
    ) -> None:
        """`per_meeting` is shared with chat Invocations, so a meeting's limit counts both, as is
        `notices`, which says how often it may be told it is over it (without it, never);
        `lifetimes` keeps the voice mute and says when a meeting is over, which winds its voice
        down."""
        self._lifetimes = lifetimes
        self._parts = _Parts(answers, tts, pages, chat, record, phrases, timing, now, self._resting)
        self._floor = floor
        self._per_meeting = per_meeting
        self._notices = notices
        self._listening_to = lifetimes.keep(dict[MeetingId, set[str]]())
        """Who the Agent is waiting on for a question, after the Wake Phrase alone."""
        self._meetings: dict[MeetingId, _MeetingVoice] = {}
        lifetimes.when_over(self._wind_down)

    async def handle(self, invocation: VoiceInvocation) -> None:
        """Answer aloud, after any answer already being spoken. Never raises."""
        asked_at = loop_seconds()
        meeting_id = invocation.meeting_id
        # A question still on its way mustn't warm an over meeting's voices again, which
        # nothing would ever release.
        if self._lifetimes.is_over(meeting_id):
            log.info("Ignored a spoken Invocation in meeting %s: the meeting is over", meeting_id)
            return
        if self.is_muted(meeting_id):
            log.info("Ignored a spoken Invocation in meeting %s: muted", meeting_id)
            return
        # Alongside, so whoever cut an answer off doesn't wait for its text to reach chat.
        cut_off = asyncio.create_task(self._post_cut_off_by(invocation.participant, meeting_id))
        try:
            await self._handle(invocation, asked_at)
        finally:
            await cut_off

    async def _handle(self, invocation: VoiceInvocation, asked_at: float) -> None:
        meeting_id = invocation.meeting_id
        # A question that went on takes the place of its first part, already counted.
        replaces = invocation.continues and self.withdraw(meeting_id, invocation.participant)
        if not replaces and not self._per_meeting.try_acquire(meeting_id):
            log.warning("Ignored a spoken Invocation in meeting %s: over its rate", meeting_id)
            await self.say_too_many(meeting_id)
            return
        self._parts.phrases.prepare(invocation.language)
        with tracing.operation(
            "answer-aloud",
            meeting_id=meeting_id,
            input=invocation.question,
            metadata={"language": invocation.language or "unknown"},
        ) as traced:
            await self._answer_aloud(invocation, asked_at, traced)

    async def _post_cut_off_by(self, asker: Participant, meeting_id: MeetingId) -> None:
        """An answer to someone else that `asker` cut off by asking this is posted in chat, whole:
        its asker wanted it still. Telling the Agent to stop asks nothing, so posts nothing."""
        meeting = self._meetings.get(meeting_id)
        if meeting is None:
            return
        muted = meeting.mute_count
        for answer in [a for a in meeting.spoken if a.cut_off_by(asker.key)]:
            meeting.spoken.remove(answer)
            try:
                text = await answer.unheard()
            except Exception:
                log.exception("Couldn't finish a cut-off answer in meeting %s", meeting_id)
                continue
            if text and meeting.mute_count == muted and not self._lifetimes.is_over(meeting_id):
                await _post(self._parts.chat, meeting_id, text, ANSWERED_IN_CHAT_WHEN_CUT_OFF)

    def withdraw(self, meeting_id: MeetingId, participant: Participant) -> bool:
        """Drop the answers to what `participant` asked that aren't over: they took the question
        back, or went on with it. Whether there were any."""
        meeting = self._meetings.get(meeting_id)
        if meeting is None:
            return False
        theirs = [w for w in meeting.waiting if w.asker_key == participant.key and not w.withdrawn]
        for waiting in theirs:
            waiting.withdrawn = True
            if waiting.giving_way is not None:
                waiting.giving_way.stop(StopReason.WITHDRAWN)
        return bool(theirs)

    async def say_too_many(self, meeting_id: MeetingId) -> None:
        """In chat, that a question went unanswered for the limits: silence reads as broken."""
        if self._notices is not None and self._notices.try_acquire(meeting_id):
            await _post(self._parts.chat, meeting_id, TOO_MANY_QUESTIONS)

    async def _answer_aloud(
        self, invocation: VoiceInvocation, asked_at: float, traced: tracing.Operation
    ) -> None:
        meeting_id = invocation.meeting_id
        meeting = self._meetings.setdefault(meeting_id, _MeetingVoice())
        asker = invocation.participant
        waiting = _Waiting(asker.key, asker.name)
        for other in meeting.waiting:
            if other.asker_key != asker.key and not other.withdrawn:
                other.among[asker.key] = asker.name
                waiting.among[other.asker_key] = other.asker_name
        meeting.waiting.append(waiting)
        try:
            await self._answer_in_turn(invocation, asked_at, traced, meeting, waiting)
        finally:
            meeting.waiting.remove(waiting)

    async def _answer_in_turn(
        self,
        invocation: VoiceInvocation,
        asked_at: float,
        traced: tracing.Operation,
        meeting: _MeetingVoice,
        waiting: _Waiting,
    ) -> None:
        meeting_id = invocation.meeting_id
        at = meeting.mute_count

        def cancelled() -> bool:
            return (
                waiting.withdrawn or meeting.mute_count != at or self._lifetimes.is_over(meeting_id)
            )

        try:
            await asyncio.wait_for(meeting.turn.acquire(), self._parts.timing.queue_max_s)
        except TimeoutError:
            if cancelled():
                return
            # Several people asked at once: one speaks, the rest still get their answer.
            log.info(
                "Answering a spoken Invocation in meeting %s in chat: queued too long", meeting_id
            )
            traced.output({"answered_in_chat": await self._answer_in_chat(invocation, cancelled)})
            return
        try:
            if cancelled():
                return
            answer = _Answer(
                self._parts, self._floor(meeting_id), meeting, waiting, invocation, asked_at
            )
            waiting.giving_way = answer.giving_way
            await answer.run()
            traced.output({"spoken": " ".join(answer.written)})
        except Exception:
            log.exception("Couldn't answer a spoken Invocation in meeting %s", meeting_id)
            await self._show_resting(meeting_id)
        finally:
            meeting.turn.release()
            if self._lifetimes.is_over(meeting_id) and not meeting.turn.locked():
                self._meetings.pop(meeting_id, None)

    async def _answer_in_chat(
        self, invocation: VoiceInvocation, cancelled: Callable[[], bool]
    ) -> str:
        """What was posted in chat, if anything."""
        try:
            reply = await self._parts.reply_to(invocation)
            max_chars = self._parts.timing.max_chars
            written = [s async for s in spoken_sentences(reply.text, max_chars)]
            if not await reply.may_share() or cancelled():
                return ""
        except Exception:
            log.exception(
                "Couldn't answer a queued Invocation in meeting %s", invocation.meeting_id
            )
            return ""
        if written:
            await _post(
                self._parts.chat,
                invocation.meeting_id,
                addressed_to(invocation.participant.name, " ".join(written)),
                ANSWERED_IN_CHAT_WHILE_BUSY,
            )
        return " ".join(written)

    def hear(self, signal: VoiceSignal) -> None:
        """A participant's speech (`VoiceListening`'s `overheard`): gives way to whoever speaks
        over the Agent. Only hands the work on."""
        meeting = self._meetings.get(signal.meeting_id)
        if meeting is not None and meeting.speaking is not None:
            meeting.speaking.giving_way.hear(signal)

    async def show_listening(self, listening: Listening) -> None:
        """After the Wake Phrase alone (`VoiceListening`'s `on_listening`): chime and show
        "Listening…", back to rest when it lapses. Not while muted, and not while an answer is
        on its way or being spoken: a name said again at the end of a question would chime over
        it, and the lapse would show the Agent at rest mid-answer."""
        meeting_id = listening.meeting_id
        meeting = self._meetings.get(meeting_id)
        waiting_on = self._listening_to.setdefault(meeting_id, set())
        if listening.listening:
            waiting_on.add(listening.participant.key)
        else:
            waiting_on.discard(listening.participant.key)
        if self._lifetimes.is_over(meeting_id) or self.is_muted(meeting_id):
            return
        if meeting is not None and meeting.turn.locked():
            return
        if listening.listening:
            await self._parts.pages.control(meeting_id, Control.CHIME)
        await self._show_resting(meeting_id)

    def is_muted(self, meeting_id: MeetingId) -> bool:
        return self._lifetimes.is_muted(meeting_id, Mute.VOICE)

    async def mute(self, meeting_id: MeetingId, muted: bool) -> None:
        """Mute: stop speaking now and ignore spoken Invocations until unmuted."""
        if muted:
            self._lifetimes.mute(meeting_id, Mute.VOICE, True)
            meeting = self._meetings.get(meeting_id)
            if meeting is not None:
                meeting.mute_count += 1
                if meeting.speaking is not None:
                    meeting.speaking.giving_way.stop(StopReason.MUTED)
            await self._parts.pages.set_state(meeting_id, VoiceState.MUTED)
            return
        if self.is_muted(meeting_id):
            self._lifetimes.mute(meeting_id, Mute.VOICE, False)
            await self._show_resting(meeting_id)

    async def _show_resting(self, meeting_id: MeetingId) -> None:
        await self._parts.pages.set_state(meeting_id, self._resting(meeting_id))

    def _resting(self, meeting_id: MeetingId) -> VoiceState:
        """What the tile shows while no answer is on its way."""
        if self.is_muted(meeting_id):
            return VoiceState.MUTED
        # Several people may have called the Agent: one falling silent leaves the others.
        return VoiceState.LISTENING if self._listening_to.get(meeting_id) else VoiceState.IDLE

    async def on_report(self, meeting_id: MeetingId, report: PageReport) -> None:
        """What the meeting's page reports (`voice.page.OnReport`)."""
        if report.kind == "ready" and not self._lifetimes.is_over(meeting_id):
            # The bot is in the call: have a voice and its phrases ready before anyone asks.
            self._parts.tts.keep_warm(meeting_id, None)
            self._parts.phrases.prepare(None)
            self._parts.phrases.prepare("hi-IN")
            return
        meeting = self._meetings.get(meeting_id)
        if meeting is not None and meeting.speaking is not None:
            meeting.speaking.playback.report(report, self._parts.now())

    async def _wind_down(self, meeting_id: MeetingId) -> None:
        """The meeting is over: stop any answer being spoken, drop those queued behind it, and
        let go of its voices."""
        meeting = self._meetings.get(meeting_id)
        if meeting is not None and meeting.speaking is not None:
            # Kept until the answer has stopped, so the page's stop report still reaches it.
            meeting.speaking.giving_way.stop(StopReason.MEETING_OVER)
        else:
            self._meetings.pop(meeting_id, None)
        await self._parts.tts.release(meeting_id)


class _Answer:
    """One spoken answer, from question to Transcript."""

    def __init__(
        self,
        parts: _Parts,
        floor: Floor,
        meeting: _MeetingVoice,
        waiting: _Waiting,
        invocation: VoiceInvocation,
        asked_at: float,
    ) -> None:
        self.p = parts
        self.meeting = meeting
        self.waiting = waiting
        self.invocation = invocation
        self.meeting_id = invocation.meeting_id
        self.language = phrase_language(invocation.language)
        self.asked_at = asked_at
        self.timing = parts.timing
        self.floor = floor
        self.playback = _Playback()
        self.reply: SpokenReply | None = None
        self.written: list[str] = []
        self.write_failed = False
        self.recording: asyncio.Future[None] | None = None
        self.sentences = asyncio.Queue[str | None]()
        self.audio = asyncio.Queue[_Item]()
        self.over = asyncio.Event()
        """Nothing more of it will be heard."""
        self.writer: asyncio.Task[None] | None = None
        self.marks: dict[str, float] = {}
        self.giving_way = GivingWay(
            Interruption(parts.timing.interruptions),
            parts.pages,
            self.meeting_id,
            floor,
            floor_gap_s=parts.timing.floor_gap_s,
            floor_wait_s=parts.timing.floor_wait_s,
            decide_within_s=parts.timing.interruptions.decide_within_s,
        )

    async def run(self) -> None:
        self.meeting.speaking = self
        self.meeting.spoken = [a for a in self.meeting.spoken if a.may_be_cut_off] + [self]
        await self.p.pages.set_state(self.meeting_id, VoiceState.THINKING)
        self.writer = writer = asyncio.create_task(self._write())
        speaker = asyncio.create_task(self._speak())
        player = asyncio.create_task(self._play(writer, speaker))
        stopped = asyncio.create_task(self.giving_way.stopped.wait())
        try:
            await asyncio.wait({player, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if player.done():
                player.result()
            else:
                player.cancel()
                await asyncio.gather(player, return_exceptions=True)
                await self._stopped_for_good(writer, speaker)
        finally:
            ending: list[asyncio.Task[Any]] = [player, stopped, speaker]
            if not self.may_be_cut_off:
                ending.append(writer)
            for task in ending:
                task.cancel()
            await asyncio.gather(*ending, return_exceptions=True)
            await self.giving_way.aclose()
            self.meeting.speaking = None
            self.over.set()
            await self.p.pages.set_state(self.meeting_id, self.p.resting(self.meeting_id))
            self._log_latency()
            self._log_interruption()

    @property
    def may_be_cut_off(self) -> bool:
        """Someone spoke over it a moment ago, which may turn out to be a question."""
        stopped_at = self.giving_way.stopped_at
        return (
            self.giving_way.interruption.reason in _CUT_OFF_BY
            and stopped_at is not None
            and loop_seconds() - stopped_at <= _CUT_OFF_WITHIN_S
        )

    def cut_off_by(self, asker_key: str) -> bool:
        """Whether a question `asker_key` has just asked is what stopped it. One's own question
        moves on from one's own answer."""
        return (
            self.may_be_cut_off
            and asker_key != self.invocation.participant.key
            and self.giving_way.interruption.spoke_over(asker_key)
        )

    async def unheard(self) -> str:
        """The whole answer, for its asker, if any of it went unheard; empty if none did or it
        may no longer be shared."""
        await self.over.wait()
        if self.writer is not None:
            await asyncio.wait({self.writer}, timeout=_REST_WRITTEN_WITHIN_S)
            self.writer.cancel()
        said = [s for s in self.playback.segments.values() if s.text]
        heard = sum(s.sent_all and s.heard_all for s in said)
        if heard >= len(self.written) or not await self._may_share():
            return ""
        return self._for_asker(self.written)

    def _for_asker(self, sentences: list[str]) -> str:
        return addressed_to(self.invocation.participant.name, " ".join(sentences))

    def _saying_whose(self, sentence: str) -> str:
        """The answer's first sentence, opening with the asker's name if others asked too."""
        others = self.waiting.among.values()
        name = spoken_name(self.invocation.participant.name, others) if others else None
        if name is None or sentence.casefold().startswith(name.casefold()):
            return sentence
        return f"{name}, {sentence}"

    async def _stopped_for_good(
        self, writer: asyncio.Task[None], speaker: asyncio.Task[None]
    ) -> None:
        """Interrupted or muted: no more speaking (closing the Bulbul stream is the only way to
        cancel it; the warm spare takes over), and only what was heard is kept. Nor writing,
        unless a question may have cut it off: chat then gets the whole answer."""
        ending = [speaker] if self.may_be_cut_off else [writer, speaker]
        for task in ending:
            task.cancel()
        await asyncio.gather(*ending, return_exceptions=True)
        await self.giving_way.flush()
        if any(s.sent for s in self.playback.segments.values()):
            await self._wait_for_stop_report()
        await self._record(cut_off=True)

    async def _wait_for_stop_report(self) -> None:
        deadline = loop_seconds() + _STOP_REPORT_S
        while not self.playback.stop_reported:
            self.playback.changed.clear()
            left = deadline - loop_seconds()
            if left <= 0:
                log.warning("The voice page of meeting %s didn't report its stop", self.meeting_id)
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.playback.changed.wait(), left)

    # The model writes.

    async def _write(self) -> None:
        try:
            self.reply = await self.p.reply_to(self.invocation, self._searching)
            self._mark("retrieved")
            async for sentence in spoken_sentences(
                self._first_token(self.reply.text), self.timing.max_chars
            ):
                self.written.append(sentence)
                await self.sentences.put(sentence)
        except Exception:
            log.warning("The spoken answer in meeting %s failed", self.meeting_id, exc_info=True)
            self.write_failed = True
        finally:
            await self.sentences.put(None)

    async def _searching(self) -> None:
        self._mark("searching")
        await self.audio.put(_Step.SEARCHING)

    async def _first_token(self, text: AsyncIterator[str]) -> AsyncIterator[str]:
        try:
            async for delta in text:
                self._mark("first_token")
                yield delta
        finally:
            aclose = getattr(text, "aclose", None)
            if aclose is not None:
                await aclose()

    # Bulbul speaks each sentence.

    async def _speak(self) -> None:
        try:
            opened = False
            async with self.p.tts.stream(self.meeting_id, self.language) as stream:
                while (sentence := await self.sentences.get()) is not None:
                    if not opened:
                        sentence, opened = self._saying_whose(sentence), True
                    segment = _Segment(self.meeting.next_segment(), sentence)
                    started = False
                    async for frame in stream.speak(str(segment.number), sentence):
                        if not frame.pcm:
                            continue
                        if not started:
                            # Check the floor once audio exists, after synthesis latency.
                            await self.audio.put(segment)
                            started = True
                        self._mark("first_audio")
                        await self.audio.put(frame.pcm)
                    if not started:
                        await self.audio.put(_Step.FAILED)
                        return
                    await self.audio.put(_Step.SEGMENT_SAID)
        except Exception:
            log.warning("Speaking the answer in meeting %s failed", self.meeting_id, exc_info=True)
            await self.audio.put(_Step.FAILED)
        else:
            await self.audio.put(_Step.DONE)

    # The page plays.

    async def _may_share(self) -> bool:
        return self.reply is not None and await self.reply.may_share()

    async def _post_in_chat(self, sentences: list[str], note: str = "") -> None:
        if sentences and await self._may_share():
            await _post(self.p.chat, self.meeting_id, self._for_asker(sentences), note)

    async def _play(self, writer: asyncio.Task[None], speaker: asyncio.Task[None]) -> None:
        first = await self._first_item()
        if not isinstance(first, _Segment):
            # Nothing to say aloud: the model or Bulbul failed, or the answer was empty.
            await writer
            await self._apologise()
            await self._post_in_chat(self.written)
            return
        if not await self.floor.wait_free(self.timing.floor_gap_s, self.timing.floor_wait_s):
            log.info("Answered meeting %s in chat: someone kept the floor", self.meeting_id)
            speaker.cancel()
            await writer
            await self._post_in_chat(self.written, ANSWERED_IN_CHAT)
            return
        await self.p.pages.set_state(self.meeting_id, VoiceState.SPEAKING)
        failed_at = await self._stream_to_page(first)
        if failed_at is not None:
            speaker.cancel()
            await writer
            if not any(s.sent for s in self.playback.segments.values()):
                await self._apologise()
            await self._post_in_chat(self.written[failed_at:])
        await self._wait_until_heard()
        await self._record()
        if failed_at is None:
            await self._disclaim()

    async def _disclaim(self) -> None:
        """After the meeting's first answer heard in full, once: the Agent is an AI and can be
        wrong, so check what matters (ADR 0016). Only if the floor is free; else after a later
        answer."""
        if self.meeting.disclaimed:
            return
        disclaimer = self.p.phrases.disclaimer(self.language)
        if disclaimer is None or not self.floor.free(self.timing.floor_gap_s):
            return
        self.meeting.disclaimed = True
        await self._say(disclaimer)

    async def _first_item(self) -> _Item:
        """The first of Bulbul's output; "let me look that up" plays if the answer searches
        the web first."""
        item = await self.audio.get()
        while item is _Step.SEARCHING:
            looking = self.p.phrases.searching(self.language)
            if looking is not None and self.floor.free(self.timing.floor_gap_s):
                await self._play_clip(looking)
            item = await self.audio.get()
        return item

    async def _stream_to_page(self, segment: _Segment) -> int | None:
        """Send everything Bulbul says to the page; the index of the first sentence not fully
        sent if Bulbul or the page fails, else None."""
        current = segment
        self.playback.segments[segment.number] = segment
        index = 0
        while True:
            item = await self.audio.get()
            match item:
                case _Segment():
                    current = item
                    self.playback.segments[current.number] = current
                    index += 1
                case bytes():
                    if not current.sent and not await self._may_share():
                        return index
                    if not await self._send(current, item):
                        return index
                case _Step.SEGMENT_SAID:
                    current.sent_all = True
                case _Step.DONE:
                    return None
                case _Step.FAILED:
                    return index if not current.sent_all else index + 1
                case _Step.SEARCHING:
                    pass

    async def _send(self, segment: _Segment, pcm: bytes) -> bool:
        self.giving_way.start()
        if not await self.p.pages.play(self.meeting_id, segment.number, pcm):
            log.warning("The voice page of meeting %s is gone mid-answer", self.meeting_id)
            return False
        segment.sent += len(pcm) // BYTES_PER_SAMPLE
        return True

    async def _play_clip(self, pcm: bytes) -> None:
        """A phrase, as a segment of its own that never reaches the Transcript. It plays through:
        under a second long, it would only stutter if ducked or rewound for whoever is still
        finishing their question; giving way starts with the answer itself."""
        number = self.meeting.next_segment()
        await self.p.pages.set_state(self.meeting_id, VoiceState.SPEAKING)
        await self.p.pages.play(self.meeting_id, number, pcm)

    async def _apologise(self) -> None:
        apology = self.p.phrases.apology(self.language)
        if apology is None:
            return
        if not await self.floor.wait_free(self.timing.floor_gap_s, self.timing.floor_wait_s):
            return
        await self._say(apology)

    async def _say(self, phrase: bytes) -> None:
        """A phrase that people can speak over, as a segment that never reaches the Transcript."""
        segment = _Segment(self.meeting.next_segment(), "", sent_all=True)
        self.playback.segments[segment.number] = segment
        await self.p.pages.set_state(self.meeting_id, VoiceState.SPEAKING)
        if await self._send(segment, phrase):
            await self._wait_until_heard()

    async def _wait_until_heard(self) -> None:
        """Until the page has played all it was sent, or stops saying how far it got. While
        someone has paused the Agent it waits on; a stop ends this from outside (`run`), which
        then records the answer as cut off."""
        interruption = self.giving_way.interruption
        while not all(s.heard_all for s in self.playback.segments.values()):
            # Whole segments, whatever was heard of them: a resumed page starts one again.
            unheard = sum(s.sent for s in self.playback.segments.values() if not s.heard_all)
            resumes = interruption.resumes
            self.playback.changed.clear()
            try:
                await asyncio.wait_for(
                    self.playback.changed.wait(), unheard / SAMPLE_RATE_HZ + _HEARD_GRACE_S
                )
            except TimeoutError:
                if self.giving_way.held or interruption.resumes != resumes:
                    continue
                log.warning("The voice page of meeting %s stopped reporting", self.meeting_id)
                return

    async def _record(self, *, cut_off: bool = False) -> None:
        """What was heard of the answer, as the Agent's Utterance, once: a disclaimer cut off
        after it doesn't record it again. An interruption or mute meanwhile doesn't undo it."""
        if self.recording is None and (utterance := self._heard(cut_off=cut_off)) is not None:
            self.recording = asyncio.ensure_future(self.p.record(utterance))
        if self.recording is not None:
            await asyncio.shield(self.recording)

    def _heard(self, *, cut_off: bool) -> Utterance | None:
        heard = _heard_text(self.playback.segments.values())
        started = [s.started_at for s in self.playback.segments.values() if s.started_at]
        if not heard or not started:
            return None
        if cut_off:
            heard += CUT_OFF
        ended_at = self.playback.last_heard_at or self.p.now()
        return Utterance(
            meeting_id=self.meeting_id,
            participant=AGENT,
            started_at=min(started),
            ended_at=max(ended_at, min(started)),
            text=heard,
            language=self.language,
            by_agent=True,
        )

    def _mark(self, name: str) -> None:
        self.marks.setdefault(name, loop_seconds())

    def _log_latency(self) -> None:
        if self.playback.first_heard_at is not None:
            self.marks.setdefault("first_heard", self.playback.first_heard_at)

        def ms(name: str) -> str:
            at = self.marks.get(name)
            return "-" if at is None else f"{(at - self.asked_at) * 1000:.0f}"

        log.info(
            "Spoken answer in meeting %s (%s), ms after the question: retrieved %s, first token"
            " %s, first audio %s, first heard %s",
            self.meeting_id,
            self.language,
            ms("retrieved"),
            ms("first_token"),
            ms("first_audio"),
            ms("first_heard"),
        )

    def _log_interruption(self) -> None:
        interruption = self.giving_way.interruption
        if not interruption.interrupted and interruption.reason is None:
            return
        silent_ms = "-"
        silencing, silenced = self.giving_way.silencing_at, self.playback.silenced_at
        if silencing is not None and silenced is not None and silenced >= silencing:
            silent_ms = f"{(silenced - silencing) * 1000:.0f}"
        outcome = (
            f"stopped ({interruption.reason})" if interruption.reason is not None else "went on"
        )
        voiced = interruption.voiced_before_pause
        log.info(
            "Interruption in meeting %s: %s ms of voice, then silent %s ms after the page was"
            " told; resumed %d times, %s",
            self.meeting_id,
            "-" if voiced is None else f"{voiced.total_seconds() * 1000:.0f}",
            silent_ms,
            interruption.resumes,
            outcome,
        )


def _heard_text(segments: Iterable[_Segment]) -> str:
    """The answer's text as far as it was heard, the last segment heard trimmed to the word."""
    said: list[str] = []
    for segment in segments:
        if not segment.text or segment.sent == 0:
            continue
        if not segment.sent_all:
            break  # No total duration to estimate words from a truncated synthesis.
        if segment.heard_all:
            said.append(segment.text)
            continue
        if segment.heard > 0:
            words = segment.text.split()
            kept = round(len(words) * segment.heard / segment.sent)
            if kept:
                said.append(" ".join(words[:kept]))
        break
    return " ".join(said)


async def _post(chat: MeetingChat, meeting_id: MeetingId, text: str, note: str = "") -> None:
    """A spoken answer, or what's left of it, in the meeting's chat, cut to fit with `note`
    (why it's in chat) kept whole after it."""
    text = text.strip()
    if not text:
        return
    if note:
        text = f"{fit_chat(text, CHAT_LIMIT - len(note) - 1)} {note}"
    else:
        text = fit_chat(text, CHAT_LIMIT)
    try:
        await chat.post_in_chat(meeting_id, text)
    except Exception:
        log.exception("Couldn't post a spoken answer in meeting %s's chat", meeting_id)
