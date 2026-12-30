"""Parsing of Recall's `audio_separate_raw.data` realtime websocket messages."""

import base64
import binascii
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.core.logs import shape_of
from app.recall.errors import RecallPayloadError
from app.recall.realtime import RealtimeEvent, RecallParticipant, RecallTimestamp
from app.speech.model import AudioChunk

# Recall sends about 20 ms per packet; anything near this is not one realtime packet.
_MAX_BUFFER_CHARS = 1_000_000


class _AudioData(BaseModel):
    buffer: str = Field(max_length=_MAX_BUFFER_CHARS)
    timestamp: RecallTimestamp
    participant: RecallParticipant


_AudioPacket = RealtimeEvent[Literal["audio_separate_raw.data"], _AudioData]


def parse_audio_packet(message: str | bytes) -> AudioChunk:
    """Turn one realtime audio message into an AudioChunk of 16 kHz S16LE mono PCM."""
    try:
        audio = _AudioPacket.model_validate_json(message).data.data
        pcm = base64.b64decode(audio.buffer, validate=True)
    except ValidationError as error:
        raise RecallPayloadError(f"Unrecognised Recall audio packet: {shape_of(error)}") from None
    except binascii.Error as error:
        raise RecallPayloadError(f"Recall audio packet isn't base64: {error}") from error
    if len(pcm) % 2:
        raise RecallPayloadError("Recall audio packet is not whole 16-bit samples")
    return AudioChunk(
        participant=audio.participant.to_participant(),
        captured_at=audio.timestamp.absolute,
        pcm=pcm,
    )
