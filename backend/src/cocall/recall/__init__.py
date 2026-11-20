"""The only Recall.ai adapter: REST client and realtime payload parsing."""

from cocall.recall.audio import parse_audio_packet
from cocall.recall.client import BotId, BotStatus, RecallClient
from cocall.recall.errors import (
    RecallApiError,
    RecallError,
    RecallPayloadError,
    RecallUnavailableError,
)
from cocall.recall.transcript import RecallTranscription, RecallTranscriptReader

__all__ = [
    "BotId",
    "BotStatus",
    "RecallApiError",
    "RecallClient",
    "RecallError",
    "RecallPayloadError",
    "RecallTranscriptReader",
    "RecallTranscription",
    "RecallUnavailableError",
    "parse_audio_packet",
]
