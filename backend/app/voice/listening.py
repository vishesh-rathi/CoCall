"""Who is addressing the Agent aloud, and when their question has ended (ADR 0015).

Hears a meeting with voice on as `speech` tells it: each piece of text as soon as Sarvam has it,
and each pause long enough to end a question. Per participant, the Wake Phrase starts a question,
which ends at their next such pause once it has a word, or at `question_max`. The Wake Phrase
alone and a pause starts listening: their next speech within `listen_window` is the question,
and silence past it drops back to idle without a word.

People stop for breath mid-question. When the same Utterance goes on after a question ended, the
question was not over: it is asked again whole, `continues` telling the answer to the part before
to give way. A question two microphones in one room both picked up is asked once. Noise is not
speech: once Sarvam finds no words in what goes on after a question, the question has ended, and
whoever is only noisy holds no floor and interrupts nobody.

A sentence that opens with the Agent's name but no pause after it may speak to the Agent or only
about it. It is followed like any question, and once it has ended `speaks_to_agent` judges which
(`voice.addressing`); until then nothing shows that the Agent heard it.

Only the Sarvam pipeline tells the listener anything: with Recall's own transcription (the
fallback, ADR 0005) there is no voice.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from enum import Enum, auto
from functools import partial
from weakref import WeakSet

from app.core.lifetimes import MeetingLifetimes, Mute
from app.core.meeting_lookups import MeetingFlag
from app.core.rate_limit import RateLimiter
from app.speech.model import (
    QUESTION_PAUSE,
    NoWordsHeard,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    VoicedFor,
    VoiceSignal,
)
from app.transcript.agent_name import bare_name, normalised, without_phantom_name
from app.transcript.model import MeetingId, Participant
from app.transcript.romanised import heard_language
from app.voice.floor import Floor
from app.voice.interruptions import is_backchannel, is_stop_request, takes_question_back
from app.voice.wake import addressed, ends_sentence, perhaps_addressed

log = logging.getLogger(__name__)


type SpeaksToAgent = Callable[[str], Awaitable[bool]]
"""Whether a sentence that opens with the Agent's name is said to it (`AddressJudge`)."""


@dataclass(frozen=True, slots=True)
class VoiceTiming:
    question_max: timedelta = timedelta(seconds=20)
    """A spoken question is cut off at this length."""
    listen_window: timedelta = timedelta(seconds=6)
    """After the Wake Phrase alone, how long the Agent waits for the question."""
    question_end: timedelta = QUESTION_PAUSE
    """How long a participant has been quiet when their pause is told."""


DEFAULT_VOICE_TIMING = VoiceTiming()

_SAME_MOMENT = timedelta(seconds=1)
_SAME_WORDS = 0.8
"""Two participants' questions that begin and end within `_SAME_MOMENT` of each other and are this
much alike are one voice in two microphones, transcribed twice."""


@dataclass(frozen=True, slots=True)
class VoiceInvocation:
    """A question someone asked the Agent aloud, ended at `ended_at` on the bridge's clock."""

    meeting_id: MeetingId
    participant: Participant
    question: str
    language: str | None
    ended_at: datetime
    continues: bool = False
    """The asker's last question went on after a pause; this is all of it, and replaces it."""


@dataclass(frozen=True, slots=True)
class Listening:
    """The Agent starts (or stops) waiting for `participant`'s question after the Wake Phrase
    alone: the page chimes and shows "Listening…" while `listening`."""

    meeting_id: MeetingId
    participant: Participant
    listening: bool


def _ignore(*_: object) -> None:
    pass


@dataclass(frozen=True, slots=True)
class _Said:
    """A question as someone's microphone heard it."""

    participant_key: str
    text: str
    from_: datetime
    until: datetime

    def same_voice_as(self, other: "_Said") -> bool:
        return (
            self.participant_key != other.participant_key
            and abs(self.from_ - other.from_) <= _SAME_MOMENT
            and abs(self.until - other.until) <= _SAME_MOMENT
            and SequenceMatcher(None, self.text, other.text, autojunk=False).ratio() >= _SAME_WORDS
        )


class VoiceListening:
    """One per process: a listener for each meeting with voice on, and the per-sender limit
    shared across that meeting's reconnections."""

    def __init__(
        self,
        *,
        voice_on: MeetingFlag,
        on_invocation: Callable[[VoiceInvocation], object],
        on_listening: Callable[[Listening], object] = _ignore,
        overheard: Callable[[VoiceSignal], object] = _ignore,
        on_taken_back: Callable[[MeetingId, Participant], object] = _ignore,
        on_too_many: Callable[[MeetingId], object] = _ignore,
        per_sender: RateLimiter,
        speaks_to_agent: SpeaksToAgent | None = None,
        timing: VoiceTiming = DEFAULT_VOICE_TIMING,
        lifetimes: MeetingLifetimes,
    ) -> None:
        """The callbacks are called in the pipeline's task, so they must only hand the work on,
        never wait for it. `overheard` is told every participant's signal, for giving way to
        whoever speaks over the Agent, but not the runs of someone who is only noisy.
        `on_taken_back`: a participant called off what they asked ("CoCall, never mind").
        `on_too_many`: a question was left unanswered, its asker being over their limit.
        `speaks_to_agent` judges a name with no pause after it; without it, only the Wake Phrase
        proper counts. `per_sender` is shared with chat Invocations, so one person's limit counts
        both. Each meeting's floor lasts as long as the meeting in `lifetimes`."""
        self._voice_on = voice_on
        self._new_listener = partial(
            MeetingListener,
            timing=timing,
            per_sender=per_sender,
            on_invocation=on_invocation,
            on_listening=on_listening,
            overheard=overheard,
            on_taken_back=on_taken_back,
            on_too_many=on_too_many,
            speaks_to_agent=speaks_to_agent,
        )
        self._quiet_when_told_s = timing.question_end.total_seconds()
        self._lifetimes = lifetimes
        self._latest = lifetimes.keep(dict[MeetingId, dict[str, _Said]]())
        self._listeners = lifetimes.keep(dict[MeetingId, WeakSet[MeetingListener]]())
        self._floors = lifetimes.keep(dict[MeetingId, Floor]())

    def floor(self, meeting_id: MeetingId) -> Floor:
        """Who is speaking in the meeting, kept across its ingest reconnections: each
        connection's listener holds it for those it hears."""
        floor = self._floors.get(meeting_id)
        if floor is None:
            floor = self._floors[meeting_id] = Floor(quiet_when_told_s=self._quiet_when_told_s)
        return floor

    async def listen(self, meeting_id: MeetingId) -> "MeetingListener | None":
        """The meeting's listener, or None if its voice is off: a `speech.Listen`."""
        if not await self._voice_on(meeting_id):
            return None
        listener = self._new_listener(
            meeting_id,
            floor=self.floor(meeting_id),
            latest=self._latest.setdefault(meeting_id, {}),
        )
        self._listeners.setdefault(meeting_id, WeakSet()).add(listener)
        listener.mute(self._lifetimes.is_muted(meeting_id, Mute.VOICE))
        return listener

    def mute(self, meeting_id: MeetingId, muted: bool) -> None:
        for listener in self._listeners.get(meeting_id, ()):
            listener.mute(muted)


class _Phase(Enum):
    IDLE = auto()
    ASKING = auto()
    """The Wake Phrase was said; the question goes on until a pause."""
    LISTENING = auto()
    """The Wake Phrase alone and a pause: waiting for the question."""


@dataclass(frozen=True, slots=True)
class _Asked:
    """A question that ended at a pause, in case its Utterance goes on."""

    question: list[str]
    language: str | None
    since: datetime
    doubted: str | None = None
    """As in `_Hearing`."""


@dataclass
class _Hearing:
    """One participant's state."""

    participant: Participant
    phase: _Phase = _Phase.IDLE
    last_text: str = ""
    """The latest piece heard, to tell whether the next starts a sentence."""
    question: list[str] = field(default_factory=list[str])
    language: str | None = None
    asked_from: datetime | None = None
    wake_ended_at: datetime | None = None
    speaking: bool = False
    chimed: bool = False
    asked: _Asked | None = None
    continues: bool = False
    """The question goes on from one already asked."""
    doubted: str | None = None
    """The name as written, when nothing but it says the question is the Agent's."""
    timer: asyncio.TimerHandle | None = None

    def cancel_timer(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None


@dataclass(eq=False)
class MeetingListener:
    """Hears one meeting (a `speech.SpeechListener`)."""

    meeting_id: MeetingId
    timing: VoiceTiming
    per_sender: RateLimiter
    on_invocation: Callable[[VoiceInvocation], object]
    on_listening: Callable[[Listening], object]
    overheard: Callable[[VoiceSignal], object]
    on_taken_back: Callable[[MeetingId, Participant], object]
    on_too_many: Callable[[MeetingId], object]
    floor: Floor
    latest: dict[str, _Said]
    """Each participant's latest question, to tell one voice heard by two microphones."""
    speaks_to_agent: SpeaksToAgent | None = None
    _judging: dict[str, asyncio.Task[None]] = field(default_factory=dict[str, asyncio.Task[None]])
    """Each participant's doubted question still being judged."""
    _noisy: set[str] = field(default_factory=set[str])
    """Participants whose latest sound held no words, and hasn't paused since."""
    _hearing: dict[str, _Hearing] = field(default_factory=dict[str, _Hearing])
    _muted: bool = False

    def mute(self, muted: bool) -> None:
        self._muted = muted
        if muted:
            self._forget_questions()

    def hear(self, signal: VoiceSignal) -> None:
        # Everyone heard is a person: the Agent's own audio is in no participant's stream
        # (ADR 0015), so nobody is ignored by name, and a guest calling themselves "CoCall" is
        # heard like anyone else (security review F7).
        # The floor first, so an answer to a question this pause ends sees the asker quiet.
        if not self._note_presence(signal):
            return
        try:
            self.overheard(signal)
        except Exception:
            log.exception("Couldn't hand on a voice signal in meeting %s", self.meeting_id)
        if not (self._muted or isinstance(signal, VoicedFor)):
            self._follow(signal)

    def _note_presence(self, signal: VoiceSignal) -> bool:
        """Keep the floor and who is only noisy up to date; False for a noisy participant's run
        of voice, which nobody is told of."""
        key = signal.participant.key
        match signal:
            case SpeakingBegan():
                self._noisy.discard(key)
                self.floor.began(key, source=self)
            case NoWordsHeard():
                self._noisy.add(key)
                self.floor.lost(key, source=self)
            case SpeechHeard():
                if key in self._noisy:
                    self._noisy.discard(key)
                    self.floor.began(key, source=self)
            case SpeakingPaused():
                self._noisy.discard(key)
                self.floor.paused(key, source=self)
            case VoicedFor():
                return key not in self._noisy
        return True

    def _follow(self, signal: SpeakingBegan | SpeechHeard | NoWordsHeard | SpeakingPaused) -> None:
        """What `signal` means for the participant's question."""
        hearing = self._hearing.setdefault(signal.participant.key, _Hearing(signal.participant))
        match signal:
            case SpeakingBegan():
                self._began(hearing)
            case SpeechHeard():
                self._heard(hearing, signal)
            case NoWordsHeard():
                self._paused(hearing, signal.started_at)
            case SpeakingPaused():
                self._paused(hearing, signal.at)

    def lost(self, participant: Participant) -> None:
        """Their speech can't be heard any more: they let go of the floor, and a question they
        were asking is dropped rather than answered half heard."""
        self._noisy.discard(participant.key)
        self.floor.lost(participant.key, source=self)
        self._stop_judging(participant.key)
        hearing = self._hearing.get(participant.key)
        if hearing is not None:
            self._to_idle(hearing)
            hearing.asked = None

    def stop(self) -> None:
        self.floor.clear(source=self)
        self._forget_questions()

    def _forget_questions(self) -> None:
        for key in list(self._judging):
            self._stop_judging(key)
        for hearing in self._hearing.values():
            self._to_idle(hearing)
        self._hearing.clear()

    def _began(self, hearing: _Hearing) -> None:
        if hearing.phase is _Phase.LISTENING:
            # Their question may take longer than the window to be heard: it began in time.
            hearing.cancel_timer()
            hearing.speaking = True

    def _heard(self, hearing: _Hearing, heard: SpeechHeard) -> None:
        mid_sentence = not heard.opens_utterance and not ends_sentence(hearing.last_text)
        hearing.last_text = heard.text
        if hearing.phase is _Phase.LISTENING and not self._in_window(hearing, heard.started_at):
            self._to_idle(hearing)
        if hearing.phase is _Phase.IDLE:
            self._heard_idle(hearing, heard, mid_sentence)
        else:
            self._heard_asking(hearing, heard, mid_sentence)

    def _heard_idle(self, hearing: _Hearing, heard: SpeechHeard, mid_sentence: bool) -> None:
        asked, hearing.asked = hearing.asked, None
        said = _without_phantom_name(heard)
        question = addressed(said, mid_sentence=mid_sentence) if said else None
        if question is not None:
            self._addressed(hearing, heard, question)
        elif asked is not None and not heard.opens_utterance:
            self._goes_on(hearing, heard, asked, said)
        elif said and self.speaks_to_agent is not None:
            perhaps = perhaps_addressed(
                said, mid_sentence=mid_sentence, opens_utterance=heard.opens_utterance
            )
            if perhaps is not None:
                self._addressed(hearing, heard, perhaps.question, doubted=perhaps.name)

    def _heard_asking(self, hearing: _Hearing, heard: SpeechHeard, mid_sentence: bool) -> None:
        if hearing.phase is _Phase.LISTENING:
            hearing.cancel_timer()
            hearing.phase, hearing.asked_from = _Phase.ASKING, heard.started_at
        # Saying the Wake Phrase again while asking is not part of the question.
        again = addressed(heard.text, mid_sentence=mid_sentence)
        if hearing.doubted is not None and again is not None:
            # What came before only mentioned the Agent; this calls it.
            self._addressed(hearing, heard, again)
            return
        hearing.question.append(heard.text if again is None else again)
        if again is None or again.strip():
            # A Wake Phrase said again on its own ("…? CoCall.") tells nothing of the language.
            hearing.language = heard.language or hearing.language
        self._end_if_too_long(hearing, heard.ended_at)

    def _addressed(
        self, hearing: _Hearing, heard: SpeechHeard, question: str, *, doubted: str | None = None
    ) -> None:
        log.info(
            "%s in meeting %s",
            "Wake Phrase" if doubted is None else "The Agent's name, perhaps calling it,",
            self.meeting_id,
        )
        hearing.doubted = doubted
        hearing.phase = _Phase.ASKING
        hearing.question = [question]
        hearing.language = heard.language
        hearing.asked_from = heard.started_at
        hearing.wake_ended_at = heard.ended_at
        self._end_if_too_long(hearing, heard.ended_at)

    def _goes_on(self, hearing: _Hearing, heard: SpeechHeard, asked: _Asked, said: str) -> None:
        """More of the Utterance a question ended in: the question wasn't over, unless they only
        said "ok" or "thank you" after it, or have asked for as long as a question may take."""
        if not said or is_backchannel(said) or is_stop_request(said):
            hearing.asked = asked
            return
        if heard.started_at - asked.since >= self.timing.question_max:
            return
        hearing.phase, hearing.continues = _Phase.ASKING, True
        hearing.question = [*asked.question, said]
        hearing.language = heard.language or asked.language
        hearing.asked_from = asked.since
        hearing.doubted = asked.doubted
        self._end_if_too_long(hearing, heard.ended_at)

    def _end_if_too_long(self, hearing: _Hearing, at: datetime) -> None:
        if hearing.asked_from is not None and at - hearing.asked_from >= self.timing.question_max:
            self._ask(hearing, at)

    def _paused(self, hearing: _Hearing, at: datetime) -> None:
        if hearing.phase is _Phase.ASKING:
            if _has_words(hearing.question):
                self._ask(hearing, at)
                return
            hearing.phase = _Phase.LISTENING
            hearing.chimed = True
            self.on_listening(Listening(self.meeting_id, hearing.participant, listening=True))
        if hearing.phase is _Phase.LISTENING:
            hearing.speaking = False
            self._wait_for_question(hearing, at)

    def _wait_for_question(self, hearing: _Hearing, quiet_since: datetime) -> None:
        """Wait out what is left of the window, counted from the Wake Phrase's end."""
        hearing.cancel_timer()
        left = self._window_left(hearing, quiet_since)
        if left <= timedelta():
            self._to_idle(hearing)
            return
        loop = asyncio.get_running_loop()
        hearing.timer = loop.call_later(left.total_seconds(), self._window_over, hearing)

    def _window_over(self, hearing: _Hearing) -> None:
        hearing.timer = None
        if hearing.phase is _Phase.LISTENING and not hearing.speaking:
            self._to_idle(hearing)

    def _in_window(self, hearing: _Hearing, at: datetime) -> bool:
        return self._window_left(hearing, at) >= timedelta()

    def _window_left(self, hearing: _Hearing, at: datetime) -> timedelta:
        if hearing.wake_ended_at is None:
            return timedelta()
        return hearing.wake_ended_at + self.timing.listen_window - at

    def _ask(self, hearing: _Hearing, ended_at: datetime) -> None:
        parts, since = hearing.question, hearing.asked_from or ended_at
        continues, doubted = hearing.continues, hearing.doubted
        question = " ".join(part for part in parts if part)
        language = heard_language(question, hearing.language)
        participant = hearing.participant
        self._to_idle(hearing)
        self._stop_judging(participant.key)
        if is_stop_request(question):
            # Said over an answer, the Agent heard it as it spoke (`voice.interruptions`).
            log.info("Stop request in meeting %s", self.meeting_id)
            if takes_question_back(question):
                self.on_taken_back(self.meeting_id, participant)
            return
        said = _Said(participant.key, normalised(question), since, ended_at)
        if any(said.same_voice_as(other) for other in self.latest.values()):
            log.info(
                "Ignored a question in meeting %s: another microphone heard it", self.meeting_id
            )
            return
        self.latest[participant.key] = said
        invocation = VoiceInvocation(
            self.meeting_id, participant, question, language, ended_at, continues=continues
        )
        asked = _Asked(parts, language, since, doubted)
        if doubted is None:
            if self._invoke(invocation):
                hearing.asked = asked
            return
        hearing.asked = asked
        self._judging[participant.key] = asyncio.create_task(
            self._invoke_if_addressed(hearing, invocation, f"{doubted}{question}")
        )

    async def _invoke_if_addressed(
        self, hearing: _Hearing, invocation: VoiceInvocation, sentence: str
    ) -> None:
        if self.speaks_to_agent is None:
            return
        try:
            calls = await self.speaks_to_agent(sentence)
        except Exception:
            log.exception("Couldn't tell who a sentence in meeting %s speaks to", self.meeting_id)
            return
        if not calls:
            log.info("The Agent was only mentioned in meeting %s", self.meeting_id)
        if not (calls and self._invoke(invocation)):
            # Neither a mention nor a refused question goes on as one already asked.
            hearing.asked = None

    def _stop_judging(self, key: str) -> None:
        """A question that went on, or is no longer wanted, isn't judged as it was."""
        judging = self._judging.pop(key, None)
        if judging is not None:
            judging.cancel()

    def _invoke(self, invocation: VoiceInvocation) -> bool:
        """Hand the question on; False if its asker is over their limit."""
        sender = (self.meeting_id, invocation.participant.key)
        if not invocation.continues and not self.per_sender.try_acquire(sender):
            log.warning("Ignored a spoken Invocation in meeting %s: over its rate", self.meeting_id)
            self.on_too_many(self.meeting_id)
            return False
        log.info("Spoken Invocation in meeting %s", self.meeting_id)
        self.on_invocation(invocation)
        return True

    def _to_idle(self, hearing: _Hearing) -> None:
        hearing.cancel_timer()
        if hearing.chimed:
            self.on_listening(Listening(self.meeting_id, hearing.participant, listening=False))
        hearing.phase = _Phase.IDLE
        hearing.question = []
        hearing.language = hearing.asked_from = hearing.wake_ended_at = None
        hearing.speaking = hearing.chimed = hearing.continues = False
        hearing.doubted = None


def _has_words(parts: list[str]) -> bool:
    return any(char.isalnum() for part in parts for char in part)


def _without_phantom_name(heard: SpeechHeard) -> str:
    """The piece as the Transcript keeps it (`transcript.agent_name`): without a bare "CoCall"
    Saaras adds on a quiet tail, which nobody said and so must not wake the Agent. That is a
    closing sentence of only the name after others, or a later piece of only the name. The name
    alone opening an Utterance, or within a sentence, still wakes it."""
    if not heard.opens_utterance and bare_name(heard.text):
        return ""
    return without_phantom_name(heard.text)
