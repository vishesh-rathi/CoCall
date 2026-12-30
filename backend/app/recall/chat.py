"""Parsing of Recall's `participant_events.chat_message` realtime messages."""

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.bridge import ChatMessage
from app.core.logs import shape_of
from app.recall.errors import RecallPayloadError
from app.recall.realtime import RealtimeEvent, RecallParticipant, RecallTimestamp

CHAT_EVENT = "participant_events.chat_message"
_MAX_TEXT_CHARS = 10_000


class _Text(BaseModel):
    text: str = Field(max_length=_MAX_TEXT_CHARS)


class _ChatData(BaseModel):
    participant: RecallParticipant
    timestamp: RecallTimestamp
    data: _Text


_ChatEvent = RealtimeEvent[Literal["participant_events.chat_message"], _ChatData]


def parse_chat_message(message: str | bytes) -> ChatMessage:
    try:
        chat = _ChatEvent.model_validate_json(message).data.data
    except ValidationError as error:
        raise RecallPayloadError(f"Unrecognised Recall chat message: {shape_of(error)}") from None
    return ChatMessage(
        sender=chat.participant.to_participant(),
        text=chat.data.text,
        sent_at=chat.timestamp.absolute,
    )
