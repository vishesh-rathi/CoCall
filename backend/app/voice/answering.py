"""Spoken answers (ADR 0015, ticket 34): a question asked aloud, answered aloud.

Here, a meeting's answers as a whole; `voice.answer` speaks each one (`answers.Answers.spoken`
writes it, for everyone in the call).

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
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.core import tracing
from app.core.chat import TOO_MANY_QUESTIONS, addressed_to
from app.core.lifetimes import MeetingLifetimes, Mute
from app.core.rate_limit import RateLimiter
from app.speech.model import VoiceSignal, loop_seconds
from app.transcript.model import MeetingId, Participant
from app.voice.answer import (
    ANSWERED_IN_CHAT_WHEN_CUT_OFF,
    ANSWERED_IN_CHAT_WHILE_BUSY,
    DEFAULT_ANSWER_TIMING,
    Answer,
    AnswerTiming,
    MeetingChat,
    MeetingSaid,
    Parts,
    Record,
    SpokenAnswers,
    Synthesis,
    post,
)
from app.voice.floor import Floor
from app.voice.interruptions import StopReason
from app.voice.listening import Listening, VoiceInvocation
from app.voice.page import Control, PageReport, VoicePages, VoiceState
from app.voice.phrases import Phrases
from app.voice.speakable import spoken_sentences

log = logging.getLogger(__name__)


@dataclass(slots=True)
class _MeetingVoice:
    turn: asyncio.Lock = field(default_factory=asyncio.Lock)
    """Held while an answer is spoken: one at a time."""
    mute_count: int = 0
    """A mute drops queued questions, even if the host unmutes before they finish."""
    waiting: list["_Waiting"] = field(default_factory=list["_Waiting"])
    """Every question being answered or queued."""
    said: MeetingSaid = field(default_factory=MeetingSaid)
    speaking: Answer | None = None
    """The answer being spoken."""
    spoken: list[Answer] = field(default_factory=list[Answer])
    """The answer being spoken, after any a question may yet turn out to have cut off."""


@dataclass(eq=False, slots=True)
class _Waiting:
    """A question whose answer hasn't been given in full."""

    asker_key: str
    asker_name: str
    withdrawn: bool = False
    among: dict[str, str] = field(default_factory=dict[str, str])
    """Everyone else who had a question open at the same time, by key: their names."""
    answer: Answer | None = None
    """Once its turn has come."""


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
        self._parts = Parts(answers, tts, pages, chat, record, phrases, timing, now, self._resting)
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
        cut_off = [a for a in meeting.spoken if a.cut_off_by(asker.key)]
        # Claimed before any await: a new answer rebuilds `spoken` meanwhile.
        meeting.spoken = [a for a in meeting.spoken if a not in cut_off]
        for answer in cut_off:
            try:
                text = await answer.unheard()
            except Exception:
                log.exception("Couldn't finish a cut-off answer in meeting %s", meeting_id)
                continue
            if text and meeting.mute_count == muted and not self._lifetimes.is_over(meeting_id):
                await post(self._parts.chat, meeting_id, text, ANSWERED_IN_CHAT_WHEN_CUT_OFF)

    def withdraw(self, meeting_id: MeetingId, participant: Participant) -> bool:
        """Drop the answers to what `participant` asked that aren't over: they took the question
        back, or went on with it. Whether there were any."""
        meeting = self._meetings.get(meeting_id)
        if meeting is None:
            return False
        theirs = [w for w in meeting.waiting if w.asker_key == participant.key and not w.withdrawn]
        for waiting in theirs:
            waiting.withdrawn = True
            if waiting.answer is not None:
                waiting.answer.stop(StopReason.WITHDRAWN)
        return bool(theirs)

    async def say_too_many(self, meeting_id: MeetingId) -> None:
        """In chat, that a question went unanswered for the limits: silence reads as broken."""
        if self._notices is not None and self._notices.try_acquire(meeting_id):
            await post(self._parts.chat, meeting_id, TOO_MANY_QUESTIONS)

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
            answer = waiting.answer = Answer(
                self._parts,
                self._floor(meeting_id),
                meeting.said,
                waiting.among,
                invocation,
                asked_at,
            )
            await self._speak_out(meeting, answer)
            traced.output({"spoken": " ".join(answer.written)})
        except Exception:
            log.exception("Couldn't answer a spoken Invocation in meeting %s", meeting_id)
            await self._show_resting(meeting_id)
        finally:
            meeting.turn.release()
            if self._lifetimes.is_over(meeting_id) and not meeting.turn.locked():
                self._meetings.pop(meeting_id, None)

    async def _speak_out(self, meeting: _MeetingVoice, answer: Answer) -> None:
        meeting.speaking = answer
        meeting.spoken = [a for a in meeting.spoken if a.may_be_cut_off] + [answer]
        try:
            await answer.run()
        finally:
            meeting.speaking = None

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
            await post(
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
            meeting.speaking.hear(signal)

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
                    meeting.speaking.stop(StopReason.MUTED)
            await self._parts.pages.set_state(meeting_id, VoiceState.MUTED)
            return
        self._lifetimes.mute(meeting_id, Mute.VOICE, False)
        # By the tile, as `meetings` has usually recorded the unmute already.
        if self._parts.pages.state(meeting_id) is VoiceState.MUTED:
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
            meeting.speaking.report(report)

    async def _wind_down(self, meeting_id: MeetingId) -> None:
        """The meeting is over: stop any answer being spoken, drop those queued behind it, and
        let go of its voices."""
        meeting = self._meetings.get(meeting_id)
        if meeting is not None and meeting.speaking is not None:
            # Kept until the answer has stopped, so the page's stop report still reaches it.
            meeting.speaking.stop(StopReason.MEETING_OVER)
        else:
            self._meetings.pop(meeting_id, None)
        await self._parts.tts.release(meeting_id)
