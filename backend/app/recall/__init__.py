"""The only Recall.ai adapter: REST client and realtime payloads (audio, transcripts, chat)."""

from app.recall.audio import parse_audio_packet
from app.recall.chat import parse_chat_message
from app.recall.client import RecallClient
from app.recall.errors import (
    RecallApiError,
    RecallError,
    RecallPayloadError,
)
from app.recall.messages import RecallMessages
from app.recall.transcript import RecallTranscription, RecallTranscriptReader

__all__ = [
    "RecallApiError",
    "RecallClient",
    "RecallError",
    "RecallMessages",
    "RecallPayloadError",
    "RecallTranscriptReader",
    "RecallTranscription",
    "parse_audio_packet",
    "parse_chat_message",
]
