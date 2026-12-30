"""AudioChunks for one meeting in, Utterances out: one speaker per participant, one shared pool.

Speech Sarvam was sent in pieces (for voice, or for its length) is sent again whole once the
Utterance ends, if Sarvam can take it at once, and that is the text recorded: Sarvam punctuates
each utterance it is sent as finished speech, so text joined from pieces carries a full stop at
every cut, mid-sentence or not. The pieces' text, joined (`pieces`), is the fallback.

Built to keep transcribing through trouble: a participant whose worker fails gets a fresh one at
their next audio, a stream Sarvam drops has its unanswered speech sent again on a new one, a piece
whose text never comes is given up after `final_timeout_s`, and a failed delivery loses one
Utterance, never the meeting's transcription. Only a rejected API key stops it.

In a meeting with voice on (ADR 0015), each participant's speech is also told to the meeting's
`SpeechListener` as it is said: when they begin, each piece's text, and each pause long enough to
end a question, in that order, so a pause is never heard before the words it follows.
"""

import asyncio
import logging
from collections import deque
from collections.abc import AsyncIterable, Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

from app.speech.detection import (
    DEFAULT_DETECTION_TIMING,
    DetectionTiming,
    SpeechAudio,
    SpeechDetector,
    SpeechEnded,
    SpeechEvent,
    SpeechGap,
    SpeechPaused,
    SpeechResumed,
    SpeechSplit,
    SpeechStarted,
    SpeechVoiced,
)
from app.speech.model import (
    BYTES_PER_SAMPLE,
    SAMPLE_RATE_HZ,
    AudioChunk,
    Listen,
    NoWordsHeard,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    SpeechListener,
    VoicedFor,
    VoiceSignal,
    loop_seconds,
    pcm_duration,
)
from app.speech.pieces import PieceText, joined
from app.speech.recognition import (
    DEFAULT_STREAM_TIMING,
    Final,
    Recognition,
    RecognitionError,
    RecognitionRefusedError,
    RecognitionStream,
    RecognitionStreamClosedError,
    StreamTiming,
)
from app.speech.rehearing import LanguageOf, Rehearing
from app.transcript.agent_name import without_phantom_name
from app.transcript.model import MeetingId, Participant, Utterance, UtteranceSink

log = logging.getLogger(__name__)

type Keyterms = Callable[[], Awaitable[Sequence[str]]]
"""The meeting's keyterms now: asked for each new stream, so Materials uploaded mid-call count."""


async def _none() -> Sequence[str]:
    return ()


async def _voice_off(_meeting_id: MeetingId) -> SpeechListener | None:
    return None


_SYNC_ATTEMPTS = 2
"""Tries at sending a piece: the stream it was on, then one freshly opened."""
_REPLAYS = 1
"""Times a piece whose stream closed before its text came back is sent again."""
_WAKE = object()
"""Queued to wake a speaker with no audio arriving, so it sends again what a closed stream lost."""
_TIMER_SLACK_S = 0.01
"""asyncio may wake a timeout up to its clock's resolution early."""


@dataclass(frozen=True, slots=True)
class SpeakerLimits:
    """How much of a meeting is transcribed and buffered."""

    max_speakers: int = 50
    """Participants transcribed per meeting; anyone past this is logged and not transcribed."""
    backlog_bytes: int = 120 * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE
    """Two minutes of audio held per participant while they wait for Sarvam; the oldest is
    dropped past it."""
    quiet_tail: timedelta = timedelta(milliseconds=250)
    """Quiet sent after a piece's last voiced frame when it ends: the VAD (at its most
    aggressive) calls a word's soft ending quiet, so a little is kept. The rest of the quiet
    before a cut or the Utterance's end is never sent: Sarvam would bill it, and might write a
    bare "CoCall." on it (`agent_name`)."""


@dataclass(frozen=True, slots=True)
class MeetingSpeechReport:
    meeting_length: timedelta
    billed_audio: timedelta
    """Sum of Sarvam's `session.end.audio_duration_s` over every stream opened for the meeting."""
    streams_opened: int


class SpeechPipeline:
    """Transcribes meetings through one speech-to-text service. Create one per process: the
    service's streams are shared by every meeting."""

    def __init__(
        self,
        recognition: Recognition,
        *,
        timing: StreamTiming = DEFAULT_STREAM_TIMING,
        detection: DetectionTiming = DEFAULT_DETECTION_TIMING,
        limits: SpeakerLimits = SpeakerLimits(),
        listen: Listen = _voice_off,
        language_of: LanguageOf | None = None,
    ) -> None:
        """`listen` gives each meeting with voice on the listener that hears its speech as it is
        said; by default every meeting's voice is off. `language_of` tells a text's language, so
        speech Saaras couldn't place is heard again in its own (`rehearing`); without it, it
        stays as first heard."""
        self._timing = timing
        self._detection = detection
        self._limits = limits
        self._recognition = recognition
        self._listen = listen
        self._rehearing = Rehearing(recognition, language_of) if language_of else None

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms = _none,
    ) -> MeetingSpeechReport:
        """Consume the meeting's audio until it ends, delivering each Utterance to `sink`.

        Raises an ExceptionGroup of RecognitionRefusedError (nested as the task groups are) if
        the service rejects our credentials; nothing else ends it early.
        """
        utterances: asyncio.Queue[Utterance | None] = asyncio.Queue()
        speakers: dict[str, _Speaker] = {}
        every_speaker: list[_Speaker] = []
        refused: set[str] = set()
        clock = _MeetingClock()
        listener = await self._listener(meeting_id)
        try:
            async with asyncio.TaskGroup() as delivery:
                delivery.create_task(_deliver(utterances, sink))
                async with asyncio.TaskGroup() as speaking:
                    async for chunk in chunks:
                        clock.observe(chunk)
                        key = chunk.participant.key
                        speaker = speakers.get(key)
                        if speaker is None and len(speakers) >= self._limits.max_speakers:
                            if key not in refused:
                                refused.add(key)
                                log.warning(
                                    "Meeting %s has over %d speakers; "
                                    "not transcribing participant %s",
                                    meeting_id,
                                    self._limits.max_speakers,
                                    key,
                                )
                            continue
                        if speaker is None or speaker.failed:
                            speaker = _Speaker(
                                meeting_id,
                                chunk.participant,
                                self._recognition,
                                self._timing,
                                self._limits,
                                utterances,
                                keyterms,
                                listener,
                                self._rehearing,
                                _detector=SpeechDetector(
                                    self._detection, voice=listener is not None
                                ),
                            )
                            speakers[key] = speaker
                            every_speaker.append(speaker)
                            speaking.create_task(speaker.run_contained())
                        speaker.push(chunk)
                    for speaker in speakers.values():
                        speaker.finish()
                utterances.put_nowait(None)
        finally:
            if listener is not None:
                listener.stop()
        report = MeetingSpeechReport(
            meeting_length=clock.length,
            billed_audio=sum((s.billed_audio for s in every_speaker), timedelta()),
            streams_opened=sum(s.streams_opened for s in every_speaker),
        )
        log.info(
            "Meeting %s: billed for %.1f s of audio for a %.1f s meeting (%d streams)",
            meeting_id,
            report.billed_audio.total_seconds(),
            report.meeting_length.total_seconds(),
            report.streams_opened,
        )
        return report

    async def _listener(self, meeting_id: MeetingId) -> SpeechListener | None:
        try:
            return await self._listen(meeting_id)
        except Exception:
            # Voice is extra: without it, the meeting is still transcribed.
            log.exception("Couldn't tell whether meeting %s has voice on; voice is off", meeting_id)
            return None


async def _deliver(utterances: asyncio.Queue[Utterance | None], sink: UtteranceSink) -> None:
    while (utterance := await utterances.get()) is not None:
        try:
            await sink.accept(utterance)
        except Exception:
            # One Utterance lost is far better than the meeting's transcription stopping.
            log.exception(
                "Couldn't record an Utterance by participant %s in meeting %s",
                utterance.participant.key,
                utterance.meeting_id,
            )


@dataclass
class _MeetingClock:
    first: datetime | None = None
    last: datetime | None = None

    def observe(self, chunk: AudioChunk) -> None:
        end = chunk.captured_at + pcm_duration(len(chunk.pcm))
        self.first = self.first or chunk.captured_at
        self.last = max(self.last or end, end)

    @property
    def length(self) -> timedelta:
        if self.first is None or self.last is None:
            return timedelta()
        return self.last - self.first


@dataclass
class _Piece:
    """Part of an Utterance sent to Sarvam as one of its utterances, and the text it came back as.

    Sarvam can't take more than about 18 s at once, so a longer Utterance is sent in pieces."""

    audio: list[bytes] = field(default_factory=list[bytes])
    stream: RecognitionStream | None = None
    serial: int = -1
    idx: int = -1
    sent: int = 0
    dropped: bool = False
    replays: int = 0
    ended: bool = False
    """`speech_end` was sent for it on `stream`."""
    final: Final | None = None
    done: bool = False
    """Its final arrived, or never will (dropped, given up, or lost with its stream)."""
    started_at: datetime | None = None
    ended_at: datetime | None = None
    pause_after: timedelta | None = None
    """How long the speaker paused where it was cut from the next piece; None if they never
    spoke again in the Utterance."""
    voiced_upto: int = 0
    """`audio` items up to and including its last voiced frame. Quiet after it is held back
    until voice follows; a piece that never has any (the quiet tail after an Utterance's last
    words, cut at a pause) is never sent at all."""

    @property
    def voiced(self) -> bool:
        return self.voiced_upto > 0

    def sendable(self, quiet_tail_bytes: int) -> int:
        """How many `audio` items may go to Sarvam: up to its last voiced frame while it is
        being spoken, and with a short quiet tail once it has ended."""
        if not self.voiced or self.ended_at is None:
            return self.voiced_upto
        n, kept = self.voiced_upto, 0
        while n < len(self.audio) and kept + len(self.audio[n]) <= quiet_tail_bytes:
            kept += len(self.audio[n])
            n += 1
        return n


@dataclass
class _OpenUtterance:
    """An Utterance still being spoken or awaiting Sarvam's finals for its pieces."""

    started_at: datetime
    pieces: list[_Piece]
    ended_at: datetime | None = None
    whole: _Piece | None = None
    """All its speech sent again as one, once it ended in more than one piece with speech."""
    published: bool = False

    @property
    def piece(self) -> _Piece:
        return self.pieces[-1]

    @property
    def complete(self) -> bool:
        pieces = [*self.pieces, *([self.whole] if self.whole is not None else [])]
        return self.ended_at is not None and all(p.done for p in pieces)

    def text_and_language(self, sentence_pause: timedelta) -> tuple[str, str | None]:
        """Sarvam's text for the whole Utterance if it came, else its pieces' text joined."""
        whole = self.whole.final if self.whole is not None else None
        if whole is not None and whole.text.strip():
            # A bare "CoCall" Saaras adds on a quiet tail is no one's words (`agent_name`).
            return without_phantom_name(whole.text.strip()), whole.language
        finals = [p.final for p in self.pieces if p.final is not None and p.final.text.strip()]
        texts = [PieceText(p.final.text, p.pause_after) for p in self.pieces if p.final]
        longest = max(finals, key=lambda f: len(f.text), default=None)
        return joined(texts, sentence_pause), longest.language if longest else None

    def speech_to_resend(self, max_piece: timedelta, quiet_tail_bytes: int) -> bytes | None:
        """Its speech as one piece, if it ended cut between words and Sarvam can take it at once:
        every pause between its words kept whole, as Sarvam punctuates by them, but only a short
        tail of the quiet after its last words. A quiet tail is no cut between words."""
        spoken = [p for p in self.pieces if p.voiced]
        if self.ended_at is None or len(spoken) < 2:
            return None
        *before, last = spoken
        audio = b"".join(
            [*(b"".join(p.audio) for p in before), *last.audio[: last.sendable(quiet_tail_bytes)]]
        )
        return audio if pcm_duration(len(audio)) <= max_piece else None


@dataclass(frozen=True, slots=True)
class _PieceToTell:
    """A piece whose text the listener hears once Sarvam has it, in its turn."""

    piece: _Piece
    opens_utterance: bool


@dataclass
class _Awaited:
    utterance: _OpenUtterance
    piece: _Piece
    deadline: float


@dataclass
class _Speaker:
    """One participant: speech detection, their Sarvam stream, and Utterance assembly."""

    meeting_id: MeetingId
    participant: Participant
    recognition: Recognition
    timing: StreamTiming
    limits: SpeakerLimits
    utterances: asyncio.Queue[Utterance | None]
    keyterms: Keyterms
    listener: SpeechListener | None
    rehearing: Rehearing | None = None
    _detector: SpeechDetector = field(default_factory=SpeechDetector)
    _chunks: deque[AudioChunk | object | None] = field(
        default_factory=deque[AudioChunk | object | None]
    )
    _arrived: asyncio.Event = field(default_factory=asyncio.Event)
    _queued_bytes: int = 0
    _dropped_bytes: int = 0
    _stream: RecognitionStream | None = None
    _streams: list[RecognitionStream] = field(default_factory=list[RecognitionStream])
    _current: _OpenUtterance | None = None
    _awaiting: dict[tuple[int, int], _Awaited] = field(
        default_factory=dict[tuple[int, int], _Awaited]
    )
    """Pieces sent in full, by (stream serial, Sarvam's utterance index), awaiting their final."""
    _replay: list[tuple[_OpenUtterance, _Piece]] = field(
        default_factory=list[tuple[_OpenUtterance, _Piece]]
    )
    """Pieces whose stream closed before their final came, to be sent again."""
    _last_spoke_at: float = 0.0
    _last_audio_at: float = 0.0
    _to_tell: deque[VoiceSignal | _PieceToTell] = field(
        default_factory=deque[VoiceSignal | _PieceToTell]
    )
    """What the listener hears next, in order: a piece waits here until its text has come."""
    _opened_with: Sequence[str] = ()
    """The keyterms the latest stream was opened with."""
    _settling: set[asyncio.Task[None]] = field(default_factory=set[asyncio.Task[None]])
    """Pieces being heard again in their own language."""
    _reheard: timedelta = timedelta()
    failed: bool = False

    @property
    def _quiet_tail_bytes(self) -> int:
        return int(self.limits.quiet_tail.total_seconds() * SAMPLE_RATE_HZ) * BYTES_PER_SAMPLE

    @property
    def streams_opened(self) -> int:
        return len(self._streams)

    @property
    def billed_audio(self) -> timedelta:
        streamed = timedelta(seconds=sum(s.audio_duration_s or 0.0 for s in self._streams))
        return streamed + self._reheard

    def push(self, chunk: AudioChunk) -> None:
        """Queue audio; while waiting for Sarvam, the oldest beyond the backlog is dropped."""
        self._enqueue(chunk)
        self._queued_bytes += len(chunk.pcm)
        while self._queued_bytes > self.limits.backlog_bytes:
            oldest = next((c for c in self._chunks if isinstance(c, AudioChunk)), None)
            if oldest is None:
                break
            self._chunks.remove(oldest)
            self._queued_bytes -= len(oldest.pcm)
            if self._dropped_bytes == 0:
                log.warning(
                    "Dropping participant %s's oldest audio: transcription hasn't kept up",
                    self.participant.key,
                )
            self._dropped_bytes += len(oldest.pcm)

    def finish(self) -> None:
        self._enqueue(None)

    def _enqueue(self, item: AudioChunk | object | None) -> None:
        self._chunks.append(item)
        self._arrived.set()

    async def _next(self, timeout_s: float | None) -> AudioChunk | object | None:
        """The next queued item; raises TimeoutError if none comes within `timeout_s`."""
        while not self._chunks:
            self._arrived.clear()
            await asyncio.wait_for(self._arrived.wait(), timeout_s)
        item = self._chunks.popleft()
        if isinstance(item, AudioChunk):
            self._queued_bytes -= len(item.pcm)
        return item

    async def run_contained(self) -> None:
        """`run`, so that only a rejected API key ends the meeting's transcription: any other
        failure is logged, and the participant gets a fresh speaker at their next audio."""
        try:
            await self.run()
        except RecognitionRefusedError:
            raise
        except Exception:
            log.exception(
                "Transcription of participant %s failed; restarting it", self.participant.key
            )
            self.failed = True
            self._abort_streams()
            self._tell_lost()

    async def run(self) -> None:
        try:
            while True:
                try:
                    item = await self._next(self._idle_timeout())
                except TimeoutError:
                    await self._handle(self._quiet())
                else:
                    if item is None:
                        break
                    if isinstance(item, AudioChunk):
                        self.participant = item.participant
                        self._last_audio_at = loop_seconds()
                        await self._handle(self._detector.feed(item))
                await self._resend_lost()
                self._give_up_late_finals()
                await self._maintain_stream()
            await self._handle(self._detector.cut())
            await self._resend_lost()
            await self._close_stream()
            await asyncio.gather(*self._settling)
            self._report_untranscribed()
        except BaseException:
            # Cancelled (the grace after a call ran out) or failed: free Sarvam's slots now.
            self._abort_streams()
            raise

    def _quiet(self) -> Iterable[SpeechEvent]:
        """No audio has arrived for a while: a pause, if long enough to end something."""
        quiet_s = loop_seconds() - self._last_audio_at + _TIMER_SLACK_S
        if quiet_s >= self._detector.timing.turn_pause.total_seconds():
            return self._detector.cut()
        if quiet_s >= self._detector.timing.question_pause.total_seconds():
            return self._detector.pause()
        return ()

    def _idle_timeout(self) -> float | None:
        waits: list[float] = []
        if self._detector.waits_for_quiet:
            # No audio arriving at all (muted, dropped) is a pause too.
            quiet_s = loop_seconds() - self._last_audio_at
            timing = self._detector.timing
            waits.append(max(timing.turn_pause.total_seconds() - quiet_s, 0.0))
            if self._detector.voice:
                question_s = timing.question_pause.total_seconds() - quiet_s
                if question_s > 0:
                    waits.append(question_s)
        elif self._stream is not None:
            waits.append(self.timing.keepalive_s)
            if self.recognition.contended:
                waits.append(self.timing.contended_idle_s)
        if self._awaiting:
            earliest = min(a.deadline for a in self._awaiting.values())
            waits.append(max(earliest - loop_seconds(), 0.0))
        return min(waits) if waits else None

    async def _handle(self, events: Iterable[SpeechEvent]) -> None:
        for event in events:
            if isinstance(event, SpeechResumed | SpeechPaused | SpeechVoiced):
                self._signal(event)
            else:
                await self._assemble(event)
        self._tell_heard()

    def _signal(self, event: SpeechResumed | SpeechPaused | SpeechVoiced) -> None:
        match event:
            case SpeechResumed(at):
                self._tell_later(SpeakingBegan(self.meeting_id, self.participant, at))
            case SpeechPaused(at):
                self._tell_later(SpeakingPaused(self.meeting_id, self.participant, at))
            case SpeechVoiced(since, voiced, over):
                # At once: it can't wait behind speech still awaiting its text.
                self._tell(VoicedFor(self.meeting_id, self.participant, since, voiced, over))

    async def _assemble(
        self, event: SpeechStarted | SpeechAudio | SpeechSplit | SpeechGap | SpeechEnded
    ) -> None:
        if isinstance(event, SpeechStarted):
            await self._utterance_starts(event)
            return
        utterance = self._current
        if utterance is None:
            return
        match event:
            case SpeechAudio(pcm, voiced):
                await self._speech_continues(utterance, pcm, voiced)
            case SpeechSplit(at):
                await self._split(utterance, at)
            case SpeechGap(pause):
                self._gap(utterance, pause)
            case SpeechEnded(at):
                await self._utterance_ends(utterance, at)

    async def _utterance_starts(self, event: SpeechStarted) -> None:
        first = _Piece([event.pre_roll], started_at=event.at, voiced_upto=1)
        self._current = _OpenUtterance(event.at, [first])
        self._tell_later(SpeakingBegan(self.meeting_id, self.participant, event.at))
        await self._sync(self._current)

    async def _speech_continues(self, utterance: _OpenUtterance, pcm: bytes, voiced: bool) -> None:
        piece = utterance.piece
        piece.audio.append(pcm)
        if voiced:
            # Quiet held back before it goes too: a pause between words.
            piece.voiced_upto = len(piece.audio)
        await self._sync(utterance)

    async def _split(self, utterance: _OpenUtterance, at: datetime) -> None:
        self._piece_ends(utterance, at)
        await self._sync(utterance, piece_ends=True)
        utterance.pieces.append(_Piece(started_at=at))
        await self._resend_lost()

    def _gap(self, utterance: _OpenUtterance, pause: timedelta) -> None:
        # Pieces cut in this one pause (a quiet tail past a limit) share it.
        for cut in utterance.pieces[:-1]:
            if cut.pause_after is None:
                cut.pause_after = pause

    async def _utterance_ends(self, utterance: _OpenUtterance, at: datetime) -> None:
        self._piece_ends(utterance, at)
        await self._sync(utterance, piece_ends=True)
        utterance.ended_at = at
        await self._resend_whole(utterance)
        self._publish_if_complete(utterance)
        self._current = None
        self._last_spoke_at = loop_seconds()

    async def _resend_whole(self, utterance: _OpenUtterance) -> None:
        """Send the ended Utterance's speech again as one, so Sarvam punctuates its sentences
        rather than each piece; its pieces' text stays the voice listener's and the fallback.
        Costs Sarvam audio once more for only speech it was sent in pieces."""
        audio = utterance.speech_to_resend(self._detector.timing.max_piece, self._quiet_tail_bytes)
        if audio is None:
            return
        utterance.whole = _Piece([audio], started_at=utterance.started_at, voiced_upto=1)
        utterance.whole.ended_at = utterance.ended_at
        await self._sync(utterance, utterance.whole, piece_ends=True)

    def _piece_ends(self, utterance: _OpenUtterance, at: datetime) -> None:
        piece = utterance.piece
        piece.ended_at = at
        # Queued before it is sent, so a quick final finds its place in line.
        self._tell_later(_PieceToTell(piece, opens_utterance=len(utterance.pieces) == 1))

    def _tell_later(self, told: VoiceSignal | _PieceToTell) -> None:
        if self.listener is not None:
            self._to_tell.append(told)

    def _tell_heard(self) -> None:
        """Tell the listener everything up to the first piece still awaiting its text."""
        while self._to_tell:
            told = self._to_tell[0]
            if isinstance(told, _PieceToTell) and not told.piece.done:
                return
            self._to_tell.popleft()
            signal = self._heard(told) if isinstance(told, _PieceToTell) else told
            if signal is not None:
                self._tell(signal)

    def _tell_lost(self) -> None:
        """What was waiting to be told is gone with this speaker; the listener mustn't wait for
        it, or the floor would stay theirs until they spoke again."""
        self._to_tell.clear()
        if self.listener is None:
            return
        try:
            self.listener.lost(self.participant)
        except Exception:
            log.exception("Voice listener failed on losing participant %s", self.participant.key)

    def _tell(self, signal: VoiceSignal) -> None:
        if self.listener is None:
            return
        try:
            self.listener.hear(signal)
        except Exception:
            # Voice is extra: a listener's failure never touches the Transcript.
            log.exception("Voice listener failed on participant %s's speech", self.participant.key)

    def _heard(self, told: _PieceToTell) -> SpeechHeard | NoWordsHeard | None:
        """None for a piece Sarvam never answered: whether it held words isn't known."""
        piece, final = told.piece, told.piece.final
        if final is None or piece.started_at is None or piece.ended_at is None:
            return None
        if not final.text.strip():
            return NoWordsHeard(self.meeting_id, self.participant, piece.started_at, piece.ended_at)
        return SpeechHeard(
            self.meeting_id,
            self.participant,
            final.text.strip(),
            final.language,
            piece.started_at,
            piece.ended_at,
            told.opens_utterance,
        )

    async def _sync(
        self, utterance: _OpenUtterance, piece: _Piece | None = None, *, piece_ends: bool = False
    ) -> None:
        """Bring Sarvam up to date with `piece` (the current one), reopening if the stream
        dropped; a piece that can't be sent is dropped and the Utterance goes on without it."""
        piece = piece or utterance.piece
        if not piece.dropped:
            for _ in range(_SYNC_ATTEMPTS):
                try:
                    await self._push(utterance, piece, piece_ends)
                    return
                except RecognitionStreamClosedError:
                    log.warning(
                        "Speech stream for participant %s dropped mid-Utterance; reopening",
                        self.participant.key,
                    )
                    # The stream may not have reported closing yet: never reuse it.
                    self._stream = None
                    self._forget(piece)
                except RecognitionRefusedError:
                    raise
                except RecognitionError as e:
                    log.error(
                        "Dropping part of an Utterance by participant %s: %s",
                        self.participant.key,
                        e,
                    )
                    break
            piece.dropped = True
        if piece_ends:
            piece.done = True

    def _forget(self, piece: _Piece) -> None:
        """`piece` is to be sent again from the start: whatever its old stream did is moot."""
        self._awaiting.pop((piece.serial, piece.idx), None)
        # The stream may have reported closing first, queuing it to be sent again too.
        self._replay = [(u, queued) for u, queued in self._replay if queued is not piece]
        piece.stream, piece.ended, piece.done, piece.final = None, False, False, None

    async def _push(self, utterance: _OpenUtterance, piece: _Piece, piece_ends: bool) -> None:
        sendable = piece.sendable(self._quiet_tail_bytes)
        if not sendable:
            # A piece only begins on Sarvam with speech to send; one that ends without has no text.
            piece.done = piece_ends
            return
        stream = await self._live_stream()
        if piece.stream is not stream:
            piece.stream, piece.serial, piece.ended = stream, len(self._streams) - 1, False
            piece.idx, piece.sent = await stream.start_utterance(), 0
        while piece.sent < sendable:
            await stream.send_audio(piece.audio[piece.sent])
            piece.sent += 1
        if piece_ends:
            # Registered before `speech_end` goes out, so a quick final always finds it.
            deadline = loop_seconds() + self.timing.final_timeout_s
            self._awaiting[(piece.serial, piece.idx)] = _Awaited(utterance, piece, deadline)
            await stream.end_utterance()
            piece.ended = True

    async def _live_stream(self) -> RecognitionStream:
        if self._stream is not None and not self._stream.closed:
            return self._stream
        serial = len(self._streams)
        self._opened_with = await self._current_keyterms()
        self._stream = await self.recognition.open(
            partial(self._on_final, serial),
            self._opened_with,
            on_closed=partial(self._on_closed, serial),
        )
        self._streams.append(self._stream)
        self._last_spoke_at = loop_seconds()
        return self._stream

    async def _current_keyterms(self) -> Sequence[str]:
        try:
            return await self.keyterms()
        except Exception:
            # Keyterms only sharpen recognition; without them the speech is still transcribed.
            log.exception("Couldn't read the keyterms of meeting %s", self.meeting_id)
            return ()

    async def _on_final(self, serial: int, final: Final) -> None:
        awaited = self._awaiting.pop((serial, final.utterance_idx), None)
        if awaited is None:
            log.warning("Final for an unknown Utterance by participant %s", self.participant.key)
            return
        awaited.piece.final = final
        if self.rehearing is not None and self.rehearing.doubts(final):
            # Alongside, so the stream goes on being read; the listener hears nothing said after
            # this piece until it is settled.
            settling = asyncio.create_task(self._settle(self.rehearing, awaited, final))
            self._settling.add(settling)
            settling.add_done_callback(self._settling.discard)
            return
        awaited.piece.done = True
        self._publish_if_complete(awaited.utterance)

    async def _settle(self, rehearing: Rehearing, awaited: _Awaited, final: Final) -> None:
        piece = awaited.piece
        pcm = b"".join(piece.audio[: piece.sent])
        heard = await rehearing.settled(final, pcm, self._opened_with)
        piece.final = heard.final
        if heard.billed:
            self._reheard += pcm_duration(len(pcm))
        piece.done = True
        self._publish_if_complete(awaited.utterance)

    def _on_closed(self, serial: int) -> None:
        """A closed stream sends no more finals: its pieces still awaiting one are sent again on
        a new stream, once; after that they have no text."""
        lost = [key for key in self._awaiting if key[0] == serial]
        for key in lost:
            awaited = self._awaiting.pop(key)
            piece = awaited.piece
            if piece.replays < _REPLAYS:
                piece.replays += 1
                piece.stream = None
                self._replay.append((awaited.utterance, piece))
            else:
                log.warning(
                    "A speech stream closed before transcribing part of participant %s's Utterance",
                    self.participant.key,
                )
                piece.done = True
                self._publish_if_complete(awaited.utterance)
        if self._replay:
            self._enqueue(_WAKE)

    @property
    def _mid_piece(self) -> bool:
        """A piece is open on the stream: Sarvam takes one utterance at a time per stream."""
        current = self._current
        return current is not None and current.piece.stream is not None and not current.piece.ended

    async def _resend_lost(self) -> None:
        """Pieces a closed stream lost, sent again between pieces of what is being said now."""
        while self._replay and not self._mid_piece:
            utterance, piece = self._replay.pop(0)
            log.info(
                "Sending part of participant %s's Utterance to be transcribed again",
                self.participant.key,
            )
            await self._sync(utterance, piece, piece_ends=True)
            self._publish_if_complete(utterance)

    def _give_up_late_finals(self) -> None:
        now = loop_seconds()
        for key in [key for key, a in self._awaiting.items() if a.deadline <= now]:
            awaited = self._awaiting.pop(key)
            log.warning(
                "No text within %ss for part of participant %s's Utterance; going on without it",
                self.timing.final_timeout_s,
                self.participant.key,
            )
            awaited.piece.done = True
            self._publish_if_complete(awaited.utterance)

    def _publish_if_complete(self, utterance: _OpenUtterance) -> None:
        self._tell_heard()
        if utterance.published or not utterance.complete or utterance.ended_at is None:
            return
        utterance.published = True
        text, language = utterance.text_and_language(self._detector.timing.sentence_pause)
        if text:
            self.utterances.put_nowait(
                Utterance(
                    self.meeting_id,
                    self.participant,
                    utterance.started_at,
                    utterance.ended_at,
                    text,
                    language,
                )
            )

    async def _maintain_stream(self) -> None:
        stream = self._stream
        if stream is None or self._current is not None:
            return
        idle_s = loop_seconds() - self._last_spoke_at
        if stream.closed:
            self._stream = None
        elif idle_s >= self.timing.warm_ttl_s or (
            self.recognition.contended
            and idle_s >= self.timing.contended_idle_s
            and not self._awaiting
        ):
            await self._close_stream()
        else:
            try:
                await stream.keep_alive_if_due(self.timing.keepalive_s)
            except RecognitionStreamClosedError:
                self._stream = None

    async def _close_stream(self) -> None:
        if self._stream is not None:
            stream, self._stream = self._stream, None
            await stream.end()

    def _report_untranscribed(self) -> None:
        """Pieces Sarvam never answered before the audio ended have no text: say so, and keep
        the text of the rest of their Utterances."""
        unanswered = [*((a.utterance, a.piece) for a in self._awaiting.values()), *self._replay]
        self._awaiting.clear()
        self._replay.clear()
        if not unanswered:
            return
        log.warning(
            "Audio from participant %s ended with %d part(s) of an Utterance never transcribed",
            self.participant.key,
            len(unanswered),
        )
        for utterance, piece in unanswered:
            piece.done = True
            self._publish_if_complete(utterance)

    def _abort_streams(self) -> None:
        for settling in self._settling:
            settling.cancel()
        for stream in self._streams:
            if not stream.closed:
                stream.abort()
        self._stream = None
