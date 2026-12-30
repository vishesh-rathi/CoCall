from datetime import UTC, datetime

import pytest

from app.bridge import ChatMessage
from app.recall import RecallPayloadError, parse_chat_message
from app.transcript.model import Participant
from tests.recall.packets import audio_packet, chat_packet


def test_a_chat_message_is_read_with_its_sender_text_and_time() -> None:
    message = parse_chat_message(chat_packet("@CoCall what's the price?"))

    assert message == ChatMessage(
        sender=Participant(key="200", name="Ben"),
        text="@CoCall what's the price?",
        sent_at=datetime(2026, 11, 20, 10, 16, 2, tzinfo=UTC),
    )


def test_anything_else_is_not_a_chat_message() -> None:
    with pytest.raises(RecallPayloadError):
        parse_chat_message(audio_packet())
