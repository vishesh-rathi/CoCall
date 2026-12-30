"""`voice.answering.Synthesis`, standing in for Bulbul's `TtsPool`; its `synthesize` is also the
`voice.phrases.Synthesize` the phrases are made with, as in the app."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from app.speech.model import BYTES_PER_SAMPLE
from app.transcript.model import MeetingId

SAMPLES_PER_CHAR = 10


def pcm_for(text: str) -> bytes:
    """What Bulbul speaks for `text`: `SAMPLES_PER_CHAR` samples a character."""
    return b"\x01\x00" * (len(text) * SAMPLES_PER_CHAR)


def clip_for(text: str) -> bytes:
    """What Bulbul synthesizes for a phrase: audio that differs with every text."""
    return text.encode()


@dataclass(frozen=True, slots=True)
class Frame:
    pcm: bytes


@dataclass
class FakeBulbul:
    """Speaks each sentence as `pcm_for(sentence)` in two frames; synthesizes a phrase as
    `clip_for(text)`."""

    fail_on_segment: int | None = None
    """Fail at the start of this many-th sentence (1-based)."""
    fail_opening: bool = False
    synthesis_fails: bool = False
    spoken: list[str] = field(default_factory=list[str])
    synthesized: list[tuple[str | None, str]] = field(default_factory=list[tuple[str | None, str]])
    warm: list[str | None] = field(default_factory=list[str | None])
    released: list[MeetingId] = field(default_factory=list[MeetingId])
    languages: list[str | None] = field(default_factory=list[str | None])

    @asynccontextmanager
    async def stream(
        self, meeting_id: MeetingId, language: str | None
    ) -> AsyncGenerator["FakeBulbul"]:
        if self.fail_opening:
            raise RuntimeError("no stream")
        self.languages.append(language)
        yield self

    async def speak(self, segment_id: str, text: str) -> AsyncIterator[Frame]:
        if self.fail_on_segment == len(self.spoken) + 1:
            raise RuntimeError("Bulbul closed the stream")
        self.spoken.append(text)
        pcm = pcm_for(text)
        half = len(pcm) // 2 // BYTES_PER_SAMPLE * BYTES_PER_SAMPLE
        yield Frame(pcm[:half])
        await asyncio.sleep(0)
        yield Frame(pcm[half:])

    async def synthesize(self, language: str | None, text: str) -> bytes:
        self.synthesized.append((language, text))
        if self.synthesis_fails:
            raise RuntimeError("Bulbul is down")
        return clip_for(text)

    async def aclose(self) -> None:
        pass

    def keep_warm(self, meeting_id: MeetingId, language: str | None) -> None:
        self.warm.append(language)

    async def release(self, meeting_id: MeetingId) -> None:
        self.released.append(meeting_id)
