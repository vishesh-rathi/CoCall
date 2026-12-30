import base64
import json
from typing import Any


def audio_packet(
    *, participant_id: int = 100, name: str | None = "Asha", pcm: bytes = b"\x01\x02\x03\x04"
) -> str:
    """An `audio_separate_raw.data` message shaped as in Recall's realtime audio docs."""
    message: dict[str, Any] = {
        "event": "audio_separate_raw.data",
        "data": {
            "data": {
                "buffer": base64.b64encode(pcm).decode(),
                "timestamp": {"absolute": "2026-11-20T10:15:30.250Z", "relative": 12.5},
                "participant": {
                    "id": participant_id,
                    "name": name,
                    "is_host": False,
                    "platform": "desktop",
                    "extra_data": {},
                    "email": None,
                },
            },
            "realtime_endpoint": {"id": "re-1", "metadata": {}},
            "audio_separate": {"id": "as-1", "metadata": {}},
            "recording": {"id": "rec-1", "metadata": {}},
            "bot": {"id": "bot-1", "metadata": {}},
        },
    }
    return json.dumps(message)


def _participant(participant_id: int, name: str | None) -> dict[str, Any]:
    return {
        "id": participant_id,
        "name": name,
        "is_host": False,
        "platform": "desktop",
        "extra_data": {},
        "email": None,
    }


type Word = tuple[str, float, float | None]
"""Text, start and end, in seconds relative to the start of the recording."""


def transcript_packet(
    *,
    words: list[Word],
    participant_id: int = 100,
    name: str | None = "Asha",
    language_code: str = "en",
) -> str:
    """A `transcript.data` message shaped as in Recall's real-time event payload docs."""
    message: dict[str, Any] = {
        "event": "transcript.data",
        "data": {
            "data": {
                "words": [
                    {
                        "text": text,
                        "start_timestamp": {"relative": start},
                        "end_timestamp": None if end is None else {"relative": end},
                    }
                    for text, start, end in words
                ],
                "language_code": language_code,
                "participant": _participant(participant_id, name),
            },
            "realtime_endpoint": {"id": "re-1", "metadata": {}},
            "transcript": {"id": "tr-1", "metadata": {}},
            "recording": {"id": "rec-1", "metadata": {}},
            "bot": {"id": "bot-1", "metadata": {}},
        },
    }
    return json.dumps(message)


def speech_on_packet(
    *, absolute: str, relative: float, participant_id: int = 100, name: str | None = "Asha"
) -> str:
    """A `participant_events.speech_on` message shaped as in Recall's real-time event docs."""
    message: dict[str, Any] = {
        "event": "participant_events.speech_on",
        "data": {
            "data": {
                "participant": _participant(participant_id, name),
                "timestamp": {"absolute": absolute, "relative": relative},
                "data": None,
            },
            "realtime_endpoint": {"id": "re-1", "metadata": {}},
            "participant_events": {"id": "pe-1", "metadata": {}},
            "recording": {"id": "rec-1", "metadata": {}},
            "bot": {"id": "bot-1", "metadata": {}},
        },
    }
    return json.dumps(message)


def chat_packet(
    text: str, *, participant_id: int = 200, name: str | None = "Ben", to: str = "everyone"
) -> str:
    """A `participant_events.chat_message` message shaped as in Recall's chat docs."""
    message: dict[str, Any] = {
        "event": "participant_events.chat_message",
        "data": {
            "data": {
                "participant": _participant(participant_id, name),
                "timestamp": {"absolute": "2026-11-20T10:16:02.000Z", "relative": 44.0},
                "data": {"text": text, "to": to},
            },
            "realtime_endpoint": {"id": "re-1", "metadata": {}},
            "participant_events": {"id": "pe-1", "metadata": {}},
            "recording": {"id": "rec-1", "metadata": {}},
            "bot": {"id": "bot-1", "metadata": {}},
        },
    }
    return json.dumps(message)
