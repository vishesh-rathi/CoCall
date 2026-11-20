"""The only Recall.ai adapter: REST client and realtime payload parsing."""

from cocall.recall.audio import parse_audio_packet
from cocall.recall.client import BotId, BotPhase, BotStatus, RecallClient
from cocall.recall.errors import (
    RecallApiError,
    RecallError,
    RecallPayloadError,
    RecallUnavailableError,
)

__all__ = [
    "BotId",
    "BotPhase",
    "BotStatus",
    "RecallApiError",
    "RecallClient",
    "RecallError",
    "RecallPayloadError",
    "RecallUnavailableError",
    "parse_audio_packet",
]
