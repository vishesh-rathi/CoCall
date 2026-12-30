"""One spoken answer, from question to Transcript.

Three steps run at once, a sentence at a time, so speech starts with the first one: the model
writes, Bulbul speaks each finished sentence, and the page plays what Bulbul has said, once
nobody in the call is speaking.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from typing import Any, Protocol

from app.bridge import CHAT_LIMIT
from app.core.chat import SpokenReply, addressed_to, fit_chat
from app.speech.model import VoiceSignal, loop_seconds
from app.transcript.model import MeetingId, Participant, Utterance
from app.voice.floor import Floor
from app.voice.giving_way import GivingWay
from app.voice.interruptions import (
    DEFAULT_INTERRUPTION_TIMING,
    Interruption,
    InterruptionTiming,
    StopReason,
)
from app.voice.listening import VoiceInvocation
from app.voice.names import spoken_name
from app.voice.page import PageReport, VoicePages, VoiceState
from app.voice.phrases import Phrases, phrase_language
from app.voice.playback import Playback, Segment
from app.voice.speakable import closing, spoken_sentences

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
class MeetingSaid:
    """What the Agent has said in a meeting, across its answers."""

    last_segment: int = 0
    disclaimed: bool = False
    """The AI disclaimer has been said after an answer (ADR 0016)."""

    def next_segment(self) -> int:
        self.last_segment += 1
        return self.last_segment


class _Step(Enum):
    SEARCHING = auto()
    """The answer is looking something up on the web before it is written."""
    SEGMENT_SAID = auto()
    """Bulbul has said all of the current segment."""
    DONE = auto()
    """Every sentence is said."""
    FAILED = auto()
    """Bulbul failed; nothing more will come."""


type _Item = Segment | bytes | _Step
"""What Bulbul does, in order: a segment starts, its audio, and the steps between."""


@dataclass(frozen=True, slots=True)
class Parts:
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


class Answer:
    """One spoken answer, from question to Transcript."""

    def __init__(
        self,
        parts: Parts,
        floor: Floor,
        said: MeetingSaid,
        among: Mapping[str, str],
        invocation: VoiceInvocation,
        asked_at: float,
    ) -> None:
        self.p = parts
        self.said = said
        self.among = among
        """Everyone else who has had a question open at the same time, by key: their names. Read
        as the answer is spoken; with any, it says whose it is."""
        self.invocation = invocation
        self.meeting_id = invocation.meeting_id
        self.language = phrase_language(invocation.language)
        self.asked_at = asked_at
        self.timing = parts.timing
        self.floor = floor
        self.playback = Playback(parts.pages, invocation.meeting_id)
        self.finished = False
        """Nobody speaking over it, and no page report, counts any more."""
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

    def hear(self, signal: VoiceSignal) -> None:
        """A participant's speech: gives way to whoever speaks over it."""
        if not self.finished:
            self.giving_way.hear(signal)

    def stop(self, reason: StopReason) -> None:
        if not self.finished:
            self.giving_way.stop(reason)

    def report(self, report: PageReport) -> None:
        if not self.finished:
            self.playback.report(report, self.p.now())

    async def run(self) -> None:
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
            self.finished = True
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
        heard = self.playback.sentences_heard_whole
        if heard >= len(self.written) or not await self._may_share():
            return ""
        return self._for_asker(self.written)

    def _for_asker(self, sentences: list[str]) -> str:
        return addressed_to(self.invocation.participant.name, " ".join(sentences))

    def _saying_whose(self, sentence: str) -> str:
        """The answer's first sentence, opening with the asker's name if others asked too."""
        others = self.among.values()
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
        if self.playback.any_sent:
            await self.playback.wait_for_stop_report()
        await self._record(cut_off=True)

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
        async with closing(text):
            async for delta in text:
                self._mark("first_token")
                yield delta

    # Bulbul speaks each sentence.

    async def _speak(self) -> None:
        try:
            opened = False
            async with self.p.tts.stream(self.meeting_id, self.language) as stream:
                while (sentence := await self.sentences.get()) is not None:
                    if not opened:
                        sentence, opened = self._saying_whose(sentence), True
                    if not await self._say_sentence(stream, sentence):
                        await self.audio.put(_Step.FAILED)
                        return
        except Exception:
            log.warning("Speaking the answer in meeting %s failed", self.meeting_id, exc_info=True)
            await self.audio.put(_Step.FAILED)
        else:
            await self.audio.put(_Step.DONE)

    async def _say_sentence(self, stream: SpeechStream, sentence: str) -> bool:
        """Queue Bulbul's audio of `sentence` as its own segment; False if it gave none."""
        segment = Segment(self.said.next_segment(), sentence)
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
        if started:
            await self.audio.put(_Step.SEGMENT_SAID)
        return started

    # The page plays.

    async def _may_share(self) -> bool:
        return self.reply is not None and await self.reply.may_share()

    async def _post_in_chat(self, sentences: list[str], note: str = "") -> None:
        if sentences and await self._may_share():
            await post(self.p.chat, self.meeting_id, self._for_asker(sentences), note)

    async def _play(self, writer: asyncio.Task[None], speaker: asyncio.Task[None]) -> None:
        first = await self._first_item()
        if not isinstance(first, Segment):
            # Nothing to say aloud: the model or Bulbul failed, or the answer was empty.
            await _finished(writer)
            await self._apologise()
            await self._post_in_chat(self.written)
            return
        if not await self.floor.wait_free(self.timing.floor_gap_s, self.timing.floor_wait_s):
            log.info("Answered meeting %s in chat: someone kept the floor", self.meeting_id)
            speaker.cancel()
            await _finished(writer)
            await self._post_in_chat(self.written, ANSWERED_IN_CHAT)
            return
        await self.p.pages.set_state(self.meeting_id, VoiceState.SPEAKING)
        failed_at = await self._stream_to_page(first)
        if failed_at is not None:
            speaker.cancel()
            await _finished(writer)
            if not self.playback.any_sent:
                await self._apologise()
            await self._post_in_chat(self.written[failed_at:])
        await self.playback.wait_until_heard(self.giving_way)
        await self._record()
        if failed_at is None:
            await self._disclaim()

    async def _disclaim(self) -> None:
        """After the meeting's first answer heard in full, once: the Agent is an AI and can be
        wrong, so check what matters (ADR 0016). Only if the floor is free; else after a later
        answer."""
        if self.said.disclaimed:
            return
        disclaimer = self.p.phrases.disclaimer(self.language)
        if disclaimer is None or not self.floor.free(self.timing.floor_gap_s):
            return
        self.said.disclaimed = True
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

    async def _stream_to_page(self, segment: Segment) -> int | None:
        """Send everything Bulbul says to the page; the index of the first sentence not fully
        sent if Bulbul or the page fails, else None."""
        current = segment
        self.playback.add(segment)
        index = 0
        while True:
            item = await self.audio.get()
            match item:
                case Segment():
                    current = item
                    self.playback.add(current)
                    index += 1
                case bytes():
                    if not await self._forward(current, item):
                        return index
                case _Step.SEGMENT_SAID:
                    current.sent_all = True
                case _Step.DONE:
                    return None
                case _Step.FAILED:
                    return index + current.sent_all
                case _:
                    pass

    async def _forward(self, segment: Segment, pcm: bytes) -> bool:
        """Send `pcm` on, unless the answer may no longer be shared."""
        if not segment.sent and not await self._may_share():
            return False
        return await self._send(segment, pcm)

    async def _send(self, segment: Segment, pcm: bytes) -> bool:
        self.giving_way.start()
        return await self.playback.send(segment, pcm)

    async def _play_clip(self, pcm: bytes) -> None:
        """A phrase, as a segment of its own that never reaches the Transcript. It plays through:
        under a second long, it would only stutter if ducked or rewound for whoever is still
        finishing their question; giving way starts with the answer itself."""
        number = self.said.next_segment()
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
        segment = Segment(self.said.next_segment(), "", sent_all=True)
        self.playback.add(segment)
        await self.p.pages.set_state(self.meeting_id, VoiceState.SPEAKING)
        if await self._send(segment, phrase):
            await self.playback.wait_until_heard(self.giving_way)

    async def _record(self, *, cut_off: bool = False) -> None:
        """What was heard of the answer, as the Agent's Utterance, once: a disclaimer cut off
        after it doesn't record it again. An interruption or mute meanwhile doesn't undo it."""
        if self.recording is None and (utterance := self._heard(cut_off=cut_off)) is not None:
            self.recording = asyncio.ensure_future(self.p.record(utterance))
        if self.recording is not None:
            await asyncio.shield(self.recording)

    def _heard(self, *, cut_off: bool) -> Utterance | None:
        heard = self.playback.heard_text()
        started_at = self.playback.started_at
        if not heard or started_at is None:
            return None
        if cut_off:
            heard += CUT_OFF
        ended_at = self.playback.last_heard_at or self.p.now()
        return Utterance(
            meeting_id=self.meeting_id,
            participant=AGENT,
            started_at=started_at,
            ended_at=max(ended_at, started_at),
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


async def _finished(task: asyncio.Task[None]) -> None:
    """Wait for `task` to end; unlike awaiting it, being cancelled here doesn't cancel it."""
    await asyncio.wait({task})


async def post(chat: MeetingChat, meeting_id: MeetingId, text: str, note: str = "") -> None:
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
