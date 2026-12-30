"""Local speech detection for one participant's audio, so only speech reaches Sarvam.

An Utterance ends only where the speaker pauses (`DetectionTiming`). Sarvam can't take more than
about 18 s at a time, so longer speech is handed to it in pieces, split at the gaps between
words, and the pieces' text is joined back into the one Utterance. Speech that never pauses is
ended at the first gap between words past `max_utterance`, or at the piece limit without one.

In a meeting with voice on (ADR 0015) a short pause also ends a piece, so its text, and any Wake
Phrase in it, arrives without waiting for the Utterance to end; the detector also says when the
speaker paused long enough to end a question, and when they speak again after a pause; and, as
it happens, how long each run of voice has gone on, so someone speaking over the Agent is heard
within a few frames.
"""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import webrtcvad

from app.speech.model import (
    BACKCHANNEL_MAX,
    BYTES_PER_SAMPLE,
    DUCK_AFTER,
    PAUSE_AFTER,
    QUESTION_PAUSE,
    SAMPLE_RATE_HZ,
    AudioChunk,
    pcm_duration,
)

FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE_HZ * BYTES_PER_SAMPLE * FRAME_MS // 1000
_FRAME = timedelta(milliseconds=FRAME_MS)

_AGGRESSIVENESS = 3
_TRIGGER_WINDOW_FRAMES = 10
_TRIGGER_VOICED_FRAMES = 6
_PRE_ROLL_FRAMES = 20
"""About 600 ms kept from before speech is confirmed, so the first word is never cut off."""
_RUN_BREAK_FRAMES = 3
"""A run of voice survives a gap of up to two unvoiced frames, as between syllables."""
_DELIVERY_GAP = _PRE_ROLL_FRAMES * _FRAME
"""Audio missing this long (a mute, the network) breaks a run, and what came before it is no
pre-roll for what comes after. As long as the pre-roll, so packets merely timed unevenly never
cost anyone their first word."""


@dataclass(frozen=True, slots=True)
class DetectionTiming:
    """Where Utterances and their pieces end."""

    turn_pause: timedelta = timedelta(seconds=2.0)
    """Silence that ends an Utterance: people pause over a second mid-sentence."""
    long_utterance: timedelta = timedelta(seconds=20.0)
    """Past this, a pause between sentences (`sentence_pause`) ends it too."""
    sentence_pause: timedelta = timedelta(seconds=0.7)
    max_utterance: timedelta = timedelta(seconds=60.0)
    """Speech (or noise) that never pauses is ended at the first gap between words past this."""
    max_piece: timedelta = timedelta(seconds=15.0)
    """Audio sent to Sarvam as one of its utterances; Sarvam cuts by itself at about 18 s."""
    piece_pauses: tuple[tuple[timedelta, timedelta], ...] = (
        (timedelta(seconds=8.0), timedelta(seconds=0.3)),
        (timedelta(seconds=12.0), _FRAME),
    )
    """(piece length, gap that splits it there), so a word is cut only at `max_piece`, rarely:
    a breath once 8 s long, any gap between words once 12 s long."""
    voice_piece_pause: timedelta = timedelta(seconds=0.5)
    """With voice on, a pause this long also ends a piece, so its text (and any Wake Phrase)
    arrives without waiting for the Utterance to end."""
    question_pause: timedelta = QUESTION_PAUSE
    """With voice on, a pause this long is reported (`SpeechPaused`): it ends a spoken question."""
    voiced_marks: tuple[timedelta, ...] = (DUCK_AFTER, PAUSE_AFTER, BACKCHANNEL_MAX)
    """With voice on, a run of voice is reported (`SpeechVoiced`) as it passes each, ascending."""

    def __post_init__(self) -> None:
        if self.sentence_pause >= self.turn_pause:
            raise ValueError("The sentence pause must be shorter than the turn pause")
        lengths = [length for length, _gap in self.piece_pauses]
        if lengths != sorted(lengths) or any(length >= self.max_piece for length in lengths):
            raise ValueError("Piece pauses must be ascending and start before the piece limit")
        if self.max_utterance < self.long_utterance:
            raise ValueError("The longest Utterance must be at least a long one")
        if not self.voice_piece_pause <= self.question_pause < self.turn_pause:
            raise ValueError("Need voice piece pause <= question pause < turn pause")
        if list(self.voiced_marks) != sorted(self.voiced_marks):
            raise ValueError("Voiced marks must be ascending")


DEFAULT_DETECTION_TIMING = DetectionTiming()


@dataclass(frozen=True, slots=True)
class SpeechStarted:
    at: datetime
    pre_roll: bytes


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    pcm: bytes
    voiced: bool
    """The VAD heard voice in this frame."""


@dataclass(frozen=True, slots=True)
class SpeechSplit:
    """The piece of the Utterance for Sarvam ends here; the Utterance carries on in the next."""

    at: datetime
    """When its last voiced frame ended."""


@dataclass(frozen=True, slots=True)
class SpeechGap:
    """Speech again in an Utterance after a cut between pieces: the speaker had been quiet for
    `pause` where it fell (none mid-word at the piece limit). Told at the first voiced frame
    after the cut, when the whole pause is known, which a cut can't wait for."""

    pause: timedelta


@dataclass(frozen=True, slots=True)
class SpeechEnded:
    at: datetime


@dataclass(frozen=True, slots=True)
class SpeechPaused:
    """Voice only: quiet since `at` for `question_pause`; told after the piece it ends."""

    at: datetime


@dataclass(frozen=True, slots=True)
class SpeechResumed:
    """Voice only: speech again, at `at`, after a pause that ended a piece or was told."""

    at: datetime


@dataclass(frozen=True, slots=True)
class SpeechVoiced:
    """Voice only: a run of voice from `since` has lasted `voiced`, passing one of the
    `voiced_marks`; or, with `over`, a run that passed the first mark has ended."""

    since: datetime
    voiced: timedelta
    over: bool = False


type SpeechEvent = (
    SpeechStarted
    | SpeechAudio
    | SpeechSplit
    | SpeechGap
    | SpeechEnded
    | SpeechPaused
    | SpeechResumed
    | SpeechVoiced
)


@dataclass(frozen=True, slots=True)
class _Frame:
    at: datetime
    pcm: bytes
    voiced: bool

    @property
    def end(self) -> datetime:
        return self.at + _FRAME


@dataclass(slots=True)
class _Run:
    """Voice, nearly unbroken, from `since` until `until`."""

    since: datetime
    until: datetime
    marks_passed: int = 0
    unvoiced: int = 0

    @property
    def voiced(self) -> timedelta:
        return self.until - self.since


@dataclass(slots=True)
class _Speaking:
    """The Utterance in progress: when it and its current piece started, and when its last voiced
    frame ended."""

    timing: DetectionTiming
    started_at: datetime
    voiced_until: datetime
    piece_started_at: datetime
    pause_told: bool = False
    """Voice: `SpeechPaused` was told for the current pause."""
    resumes: bool = False
    """Voice: a pause ended the current piece or was told, so the next voiced frame is
    `SpeechResumed`."""
    cut_quiet_from: datetime | None = None
    """A piece was cut since the last voiced frame, which ended here: the next is `SpeechGap`."""

    @property
    def piece_has_voice(self) -> bool:
        return self.voiced_until > self.piece_started_at

    def paused_by(self, at: datetime) -> bool:
        t = self.timing
        long = self.voiced_until - self.started_at >= t.long_utterance
        return at - self.voiced_until >= (t.sentence_pause if long else t.turn_pause)

    def piece_full_at(self, at: datetime) -> bool:
        length, gap = at - self.piece_started_at, at - self.voiced_until
        if length >= self.timing.max_piece:
            return True
        if any(length >= after and gap >= pause for after, pause in self.timing.piece_pauses):
            return True
        # Past the Utterance's limit, it ends at the first gap between words.
        return at - self.started_at >= self.timing.max_utterance and gap >= _FRAME


class SpeechDetector:
    def __init__(
        self, timing: DetectionTiming = DEFAULT_DETECTION_TIMING, *, voice: bool = False
    ) -> None:
        self.timing = timing
        self.voice = voice
        self._vad = webrtcvad.Vad(_AGGRESSIVENESS)
        self._pending = bytearray()
        self._pending_at: datetime | None = None
        self._heard_until: datetime | None = None
        self._recent: deque[_Frame] = deque(maxlen=_PRE_ROLL_FRAMES)
        self._speaking: _Speaking | None = None
        self._run: _Run | None = None

    @property
    def speaking(self) -> bool:
        return self._speaking is not None

    @property
    def waits_for_quiet(self) -> bool:
        """An Utterance, or a run of voice told as it passed a mark, is still to be ended."""
        return self.speaking or (self._run is not None and self._run.marks_passed > 0)

    def feed(self, chunk: AudioChunk) -> Iterator[SpeechEvent]:
        # Re-anchor on every chunk so a gap in delivery (mute, network) doesn't skew timestamps.
        self._pending_at = chunk.captured_at - pcm_duration(len(self._pending))
        self._pending.extend(chunk.pcm)
        for frame in self._take_frames():
            yield from self._on_frame(frame)

    def cut(self) -> Iterator[SpeechEvent]:
        """End any Utterance in progress now, e.g. when the participant's audio stops arriving."""
        yield from self._end_run()
        if self._speaking is not None:
            yield from self._end(self._speaking)

    def pause(self) -> Iterator[SpeechEvent]:
        """Voice only: no audio arriving is a pause too, so the piece in progress ends now and
        the pause is told, without waiting for the Utterance to end."""
        yield from self._end_run()
        speaking = self._speaking
        if not self.voice or speaking is None:
            return
        if speaking.piece_has_voice:
            speaking.piece_started_at, speaking.resumes = speaking.voiced_until, True
            speaking.cut_quiet_from = speaking.cut_quiet_from or speaking.voiced_until
            yield SpeechSplit(speaking.voiced_until)
        if not speaking.pause_told:
            yield self._told_pause(speaking)

    def _take_frames(self) -> Iterator[_Frame]:
        while len(self._pending) >= FRAME_BYTES and self._pending_at is not None:
            pcm = bytes(self._pending[:FRAME_BYTES])
            del self._pending[:FRAME_BYTES]
            at = self._pending_at
            self._pending_at = at + _FRAME
            yield _Frame(at, pcm, self._is_speech(pcm))

    def _is_speech(self, pcm: bytes) -> bool:
        # webrtcvad ships without type stubs.
        return bool(self._vad.is_speech(pcm, SAMPLE_RATE_HZ))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]

    def _on_frame(self, frame: _Frame) -> Iterator[SpeechEvent]:
        yield from self._skip_gap(frame)
        if self.voice and self.timing.voiced_marks:
            yield from self._follow_run(frame)
        # Pauses are measured on the bridge's clock, so a gap in delivery counts as silence.
        if self._speaking is not None and self._speaking.paused_by(frame.at):
            yield from self._end(self._speaking)
        self._recent.append(frame)
        if self._speaking is not None:
            yield from self._while_speaking(self._speaking, frame)
        elif self._triggered():
            yield self._start()

    def _skip_gap(self, frame: _Frame) -> Iterator[SpeechEvent]:
        heard_until, self._heard_until = self._heard_until, frame.end
        if heard_until is not None and frame.at - heard_until >= _DELIVERY_GAP:
            self._recent.clear()
            yield from self._end_run()

    def _while_speaking(self, speaking: _Speaking, frame: _Frame) -> Iterator[SpeechEvent]:
        if frame.voiced:
            yield from self._voice_again(speaking, frame)
        yield SpeechAudio(frame.pcm, frame.voiced)
        if speaking.paused_by(frame.end):
            yield from self._end(speaking)
            return
        voice_pause = self._voice_paused(speaking, frame.end)
        if voice_pause or speaking.piece_full_at(frame.end):
            yield from self._split(speaking, frame.end)
            speaking.resumes |= voice_pause
        if self._question_paused(speaking, frame.end):
            yield self._told_pause(speaking)

    def _voice_again(self, speaking: _Speaking, frame: _Frame) -> Iterator[SpeechEvent]:
        if speaking.cut_quiet_from is not None:
            yield SpeechGap(frame.at - speaking.cut_quiet_from)
            speaking.cut_quiet_from = None
        speaking.voiced_until, speaking.pause_told = frame.end, False
        if speaking.resumes:
            speaking.resumes = False
            yield SpeechResumed(frame.at)

    def _follow_run(self, frame: _Frame) -> Iterator[SpeechEvent]:
        run = self._run
        if not frame.voiced:
            if run is not None:
                run.unvoiced += 1
                if run.unvoiced >= _RUN_BREAK_FRAMES:
                    yield from self._end_run()
            return
        if run is None:
            run = self._run = _Run(frame.at, frame.end)
        run.until, run.unvoiced = frame.end, 0
        marks = self.timing.voiced_marks
        while run.marks_passed < len(marks) and run.voiced >= marks[run.marks_passed]:
            run.marks_passed += 1
            yield SpeechVoiced(run.since, run.voiced)

    def _end_run(self) -> Iterator[SpeechEvent]:
        run, self._run = self._run, None
        if run is not None and run.marks_passed:
            yield SpeechVoiced(run.since, run.voiced, over=True)

    def _voice_paused(self, speaking: _Speaking, at: datetime) -> bool:
        gap = at - speaking.voiced_until
        return self.voice and speaking.piece_has_voice and gap >= self.timing.voice_piece_pause

    def _question_paused(self, speaking: _Speaking, at: datetime) -> bool:
        if not self.voice or speaking.pause_told or speaking is not self._speaking:
            return False
        return at - speaking.voiced_until >= self.timing.question_pause

    def _told_pause(self, speaking: _Speaking) -> SpeechPaused:
        """Whatever cut the last piece, speech after a pause that was told is told too."""
        speaking.pause_told = speaking.resumes = True
        return SpeechPaused(speaking.voiced_until)

    def _split(self, speaking: _Speaking, at: datetime) -> Iterator[SpeechEvent]:
        if at - speaking.started_at < self.timing.max_utterance:
            # Its last word ends it, not the quiet that cut it: "haan" is no longer for its pause.
            speaking.piece_started_at = speaking.voiced_until
            speaking.cut_quiet_from = speaking.cut_quiet_from or speaking.voiced_until
            yield SpeechSplit(speaking.voiced_until)
            return
        yield SpeechEnded(speaking.voiced_until)
        self._speaking = _Speaking(self.timing, at, at, at)
        yield SpeechStarted(at, b"")

    def _triggered(self) -> bool:
        window = list(self._recent)[-_TRIGGER_WINDOW_FRAMES:]
        return sum(f.voiced for f in window) >= _TRIGGER_VOICED_FRAMES

    def _start(self) -> SpeechStarted:
        voiced = [f for f in list(self._recent)[-_TRIGGER_WINDOW_FRAMES:] if f.voiced]
        self._speaking = _Speaking(self.timing, voiced[0].at, voiced[-1].end, voiced[0].at)
        pre_roll = b"".join(f.pcm for f in self._recent)
        self._recent.clear()
        return SpeechStarted(voiced[0].at, pre_roll)

    def _end(self, speaking: _Speaking) -> Iterator[SpeechEvent]:
        self._speaking = None
        # The next Utterance's pre-roll must not reach back into this one.
        self._recent.clear()
        yield SpeechEnded(speaking.voiced_until)
        if self.voice and not speaking.pause_told:
            yield SpeechPaused(speaking.voiced_until)
