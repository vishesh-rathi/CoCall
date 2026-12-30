"""The addresses Recall's bot reaches the backend at, and keeping their secret tokens out of logs:
the ingest websocket each meeting's realtime events stream to, and the voice page (ADR 0015).

The endpoints themselves are `api.routes.ingest` and `api.routes.voice`.
"""

import logging
import re

from app.core.config import Settings

INGEST_PATH = "/recall/realtime"
VOICE_PATH = "/voice"


def ingest_url(settings: Settings, ingest_token: str) -> str:
    """The address Recall streams one meeting's realtime events to, from the public base URL."""
    base = settings.public_base_url
    websocket_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{websocket_base}{INGEST_PATH}/{ingest_token}"


def voice_page_url(settings: Settings, voice_token: str) -> str:
    """The page Recall's bot loads as one meeting's camera and microphone."""
    return f"{settings.public_base_url}{VOICE_PATH}/{voice_token}"


_TOKEN_IN_PATH = re.compile(rf"((?:{INGEST_PATH}|{VOICE_PATH})/)(?!mute(?:[\s?\"]|$))[^/\s?\"]+")
"""`/voice/mute` is the Panel's own route."""


def redacted(text: str) -> str:
    return _TOKEN_IN_PATH.sub(r"\1<token>", text)


class _RedactTokens(logging.Filter):
    """Ingest and voice tokens are secrets, so server logs show their paths without them."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                redacted(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def redact_tokens_in_server_logs() -> None:
    for name in ("uvicorn.access", "uvicorn.error"):
        server_log = logging.getLogger(name)
        if not any(isinstance(f, _RedactTokens) for f in server_log.filters):
            server_log.addFilter(_RedactTokens())
