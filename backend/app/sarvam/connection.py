"""What both of Sarvam's realtime websockets (`stt`, `tts`) share: how they are opened, paced apart,
and refused."""

import asyncio
from collections.abc import Callable

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus, WebSocketException

AUTH_HTTP = frozenset({401, 403})
RETRYABLE_HTTP = frozenset({429, 500, 502, 503})


class SarvamError(Exception):
    pass


class RetryableError(Exception):
    """Sarvam couldn't take the stream just now; the pools try again."""


def loop_seconds() -> float:
    return asyncio.get_running_loop().time()


class Pace:
    """Spaces openings apart: Sarvam rejects connections opened in a burst (close 1003) well
    below its cap."""

    def __init__(self, spacing_s: float) -> None:
        self._spacing_s = spacing_s
        self._lock = asyncio.Lock()
        self._next_open_at = 0.0

    async def wait(self) -> None:
        async with self._lock:
            delay = self._next_open_at - loop_seconds()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_open_at = loop_seconds() + self._spacing_s


async def open_websocket(
    url: str,
    api_key: str,
    *,
    refused: Callable[[int], Exception],
    open_timeout_s: float,
    close_timeout_s: float = 10.0,
) -> ClientConnection:
    """Raises `refused(status)` if Sarvam answers with an HTTP error, else RetryableError."""
    try:
        return await connect(
            url,
            additional_headers={"Api-Subscription-Key": api_key},
            open_timeout=open_timeout_s,
            close_timeout=close_timeout_s,
        )
    except InvalidStatus as e:
        raise refused(e.response.status_code) from e
    except (OSError, TimeoutError, WebSocketException) as e:
        # DNS, refused or reset connections, TLS and handshake failures: all transient.
        raise RetryableError(f"couldn't connect: {e!r}") from e
