"""Synthetic meeting audio: timelines of speech and silence per participant, as AudioChunks."""

import asyncio
import random
import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cocall.speech.model import AudioChunk
from cocall.transcript.model import Participant

MEETING_START = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
CHUNK_MS = 20
BYTES_PER_MS = 32


def speech(seconds: float, seed: int) -> bytes:
    """Loud broadband noise: webrtcvad classifies it as speech, and each seed is unique."""
    rng = random.Random(seed)
    samples = int(seconds * 16_000)
    return struct.pack(f"<{samples}h", *(int(rng.gauss(0, 6000)) for _ in range(samples)))


def silence(seconds: float) -> bytes:
    return bytes(int(seconds * 16_000) * 2)


@dataclass(frozen=True)
class Pause:
    """Wall-clock time during which no chunks arrive at all (participant muted)."""

    seconds: float


type Segment = bytes | Pause


def chunks_for(
    participant: Participant, *segments: Segment, start: datetime = MEETING_START
) -> list[AudioChunk | Pause]:
    out: list[AudioChunk | Pause] = []
    at = start
    step = CHUNK_MS * BYTES_PER_MS
    for segment in segments:
        if isinstance(segment, Pause):
            out.append(segment)
            continue
        for offset in range(0, len(segment), step):
            out.append(AudioChunk(participant, at, segment[offset : offset + step]))
            at += timedelta(milliseconds=CHUNK_MS)
    return out


def interleave(*timelines: list[AudioChunk | Pause]) -> list[AudioChunk | Pause]:
    """Merge per-participant timelines in capture order, as the bridge would deliver them."""
    merged: list[AudioChunk | Pause] = []
    iterators = [iter(t) for t in timelines]
    while iterators:
        for it in list(iterators):
            item = next(it, None)
            if item is None:
                iterators.remove(it)
            else:
                merged.append(item)
    return merged


async def stream(items: list[AudioChunk | Pause]) -> AsyncIterator[AudioChunk]:
    for item in items:
        if isinstance(item, Pause):
            await asyncio.sleep(item.seconds)
        else:
            yield item
            await asyncio.sleep(0)
