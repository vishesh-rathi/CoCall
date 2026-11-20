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
