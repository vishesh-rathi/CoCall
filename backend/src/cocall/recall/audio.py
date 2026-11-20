"""Parsing of Recall's `audio_separate_raw.data` realtime websocket messages."""

import base64
import binascii
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ValidationError

from cocall.recall.errors import RecallPayloadError
from cocall.speech.model import AudioChunk
from cocall.transcript.model import Participant


class _Timestamp(BaseModel):
    absolute: datetime


class _Participant(BaseModel):
    id: int
    name: str | None


class _AudioData(BaseModel):
    buffer: str
    timestamp: _Timestamp
    participant: _Participant


class _Envelope(BaseModel):
    data: _AudioData


class _AudioPacket(BaseModel):
    event: Literal["audio_separate_raw.data"]
    data: _Envelope


def parse_audio_packet(message: str | bytes) -> AudioChunk:
    """Turn one realtime audio message into an AudioChunk of 16 kHz S16LE mono PCM."""
    try:
        packet = _AudioPacket.model_validate_json(message)
        pcm = base64.b64decode(packet.data.data.buffer, validate=True)
    except (ValidationError, binascii.Error) as error:
        raise RecallPayloadError(f"Unrecognised Recall audio packet: {error}") from error

    audio = packet.data.data
    return AudioChunk(
        participant=_to_participant(audio.participant),
        captured_at=audio.timestamp.absolute,
        pcm=pcm,
    )


def _to_participant(participant: _Participant) -> Participant:
    key = str(participant.id)
    return Participant(key=key, name=participant.name or f"Participant {key}")
