import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from app.transcript.model import MeetingId, Participant

SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
"""Mono signed 16-bit little-endian PCM, as delivered by the bridge and accepted by Sarvam."""


@dataclass(frozen=True, slots=True)
class AudioChunk:
    participant: Participant
    captured_at: datetime
    pcm: bytes


def pcm_duration(pcm_bytes: int) -> timedelta:
    return timedelta(seconds=pcm_bytes / (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE))


def loop_seconds() -> float:
    """The running event loop's monotonic clock."""
    return asyncio.get_running_loop().time()


# What a meeting with voice on hears as it is said (ADR 0015), each timed on the bridge's clock
# and told in the order it happened for each participant.

QUESTION_PAUSE = timedelta(seconds=0.7)
"""Once someone has said the Wake Phrase, a pause this long ends their question
(`SpeakingPaused`); shorter than an Utterance's turn pause."""
DUCK_AFTER = timedelta(milliseconds=80)
"""Someone's voice this long while the Agent speaks lowers its volume."""
PAUSE_AFTER = timedelta(milliseconds=200)
"""Someone's voice this long while the Agent speaks pauses it."""
BACKCHANNEL_MAX = timedelta(seconds=0.8)
"""An interruption this short, of words like "haan" or "ok", lets the Agent go on; longer speech
stops it. With the two above, the marks a run of voice is told at (`VoicedFor`)."""


@dataclass(frozen=True, slots=True)
class SpeakingBegan:
    """The participant started speaking, or spoke again after a pause."""

    meeting_id: MeetingId
    participant: Participant
    at: datetime


@dataclass(frozen=True, slots=True)
class SpeechHeard:
    """One piece of an Utterance and Sarvam's text for it, as soon as the text arrives."""

    meeting_id: MeetingId
    participant: Participant
    text: str
    language: str | None
    started_at: datetime
    ended_at: datetime
    opens_utterance: bool
    """The first piece of its Utterance, so its text starts a sentence."""


@dataclass(frozen=True, slots=True)
class NoWordsHeard:
    """Sarvam heard a piece of what sounded like the participant's speech and found no words in it:
    noise (a fan, traffic, a television). Unlike a pause, the sound may still be going on."""

    meeting_id: MeetingId
    participant: Participant
    started_at: datetime
    ended_at: datetime


@dataclass(frozen=True, slots=True)
class SpeakingPaused:
    """The participant has been quiet since `at` for `DetectionTiming.question_pause`, and every
    piece said before it has been heard."""

    meeting_id: MeetingId
    participant: Participant
    at: datetime


@dataclass(frozen=True, slots=True)
class VoicedFor:
    """The participant's voice has run, nearly unbroken, from `since` for `voiced`: told as soon
    as the run passes each of `DetectionTiming.voiced_marks`, ahead of anything still awaiting
    its text, and once more with `over` when a run that passed the first mark ends. Someone
    speaking over the Agent is noticed from this long before their speech is confirmed."""

    meeting_id: MeetingId
    participant: Participant
    since: datetime
    voiced: timedelta
    over: bool = False


type VoiceSignal = SpeakingBegan | SpeechHeard | NoWordsHeard | SpeakingPaused | VoicedFor


class SpeechListener(Protocol):
    """Hears one meeting's speech as it is said: the Wake Phrase listener (`voice`)."""

    def hear(self, signal: VoiceSignal) -> None: ...

    def lost(self, participant: Participant) -> None:
        """The participant's speech can't be heard any more (their transcription failed), so
        nothing more, not even their pause, will be told of what they were saying."""
        ...

    def stop(self) -> None:
        """The meeting's audio has ended."""
        ...


type Listen = Callable[[MeetingId], Awaitable[SpeechListener | None]]
"""The listener for a meeting's speech, or None if its voice is off."""
