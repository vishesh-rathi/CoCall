from dataclasses import dataclass
from datetime import datetime

from cocall.transcript.model import Participant

SAMPLE_RATE_HZ = 16_000
"""Mono signed 16-bit little-endian PCM, as delivered by the bridge and accepted by Sarvam."""


@dataclass(frozen=True, slots=True)
class AudioChunk:
    participant: Participant
    captured_at: datetime
    pcm: bytes
