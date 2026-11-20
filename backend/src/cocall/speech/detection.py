"""Local speech detection for one participant's audio, so only speech reaches Sarvam."""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import webrtcvad

from cocall.speech.model import SAMPLE_RATE_HZ, AudioChunk

FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE_HZ * 2 * FRAME_MS // 1000
_FRAME = timedelta(milliseconds=FRAME_MS)

_AGGRESSIVENESS = 3
_TRIGGER_WINDOW_FRAMES = 10
_TRIGGER_VOICED_FRAMES = 6
_PRE_ROLL_FRAMES = 20
"""About 600 ms kept from before speech is confirmed, so the first word is never cut off."""
_HANGOVER_FRAMES = 27
"""About 800 ms of silence ends an Utterance; shorter pauses stay inside it."""


@dataclass(frozen=True, slots=True)
class SpeechStarted:
    at: datetime
    pre_roll: bytes


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    pcm: bytes


@dataclass(frozen=True, slots=True)
class SpeechEnded:
    at: datetime


type SpeechEvent = SpeechStarted | SpeechAudio | SpeechEnded


@dataclass(frozen=True, slots=True)
class _Frame:
    at: datetime
    pcm: bytes
    voiced: bool


class SpeechDetector:
    def __init__(self) -> None:
        self._vad = webrtcvad.Vad(_AGGRESSIVENESS)
        self._pending = bytearray()
        self._pending_at: datetime | None = None
        self._recent: deque[_Frame] = deque(maxlen=_PRE_ROLL_FRAMES)
        self._speaking = False
        self._last_voiced_end: datetime | None = None
        self._silent_frames = 0

    @property
    def speaking(self) -> bool:
        return self._speaking

    def feed(self, chunk: AudioChunk) -> Iterator[SpeechEvent]:
        # Re-anchor on every chunk so a gap in delivery (mute, network) doesn't skew timestamps.
        self._pending_at = chunk.captured_at - _duration(len(self._pending))
        self._pending.extend(chunk.pcm)
        for frame in self._take_frames():
            yield from self._on_frame(frame)

    def cut(self) -> Iterator[SpeechEvent]:
        """End any Utterance in progress now, e.g. when the participant's audio stops arriving."""
        if self._speaking:
            yield self._end()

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
        self._recent.append(frame)
        if frame.voiced:
            self._last_voiced_end = frame.at + _FRAME
            self._silent_frames = 0
        else:
            self._silent_frames += 1
        if self._speaking:
            yield SpeechAudio(frame.pcm)
            if self._silent_frames >= _HANGOVER_FRAMES:
                yield self._end()
        elif self._triggered():
            yield self._start()

    def _triggered(self) -> bool:
        window = list(self._recent)[-_TRIGGER_WINDOW_FRAMES:]
        return sum(f.voiced for f in window) >= _TRIGGER_VOICED_FRAMES

    def _start(self) -> SpeechStarted:
        self._speaking = True
        window = list(self._recent)[-_TRIGGER_WINDOW_FRAMES:]
        first_voiced = next(f for f in window if f.voiced)
        pre_roll = b"".join(f.pcm for f in self._recent)
        self._recent.clear()
        return SpeechStarted(first_voiced.at, pre_roll)

    def _end(self) -> SpeechEnded:
        self._speaking = False
        assert self._last_voiced_end is not None
        return SpeechEnded(self._last_voiced_end)


def _duration(pcm_bytes: int) -> timedelta:
    return timedelta(seconds=pcm_bytes / (SAMPLE_RATE_HZ * 2))
