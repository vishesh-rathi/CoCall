"""What both of Sarvam's realtime websockets (`stt`, `tts`) share: how they are opened, paced apart,
and refused."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus, WebSocketException

from app.speech.model import loop_seconds

log = logging.getLogger(__name__)

AUTH_HTTP = frozenset({401, 403})
_RETRYABLE_HTTP = frozenset({429, 500, 502, 503})


class SarvamError(Exception):
    pass


class RetryableError(Exception):
    """Sarvam couldn't take the stream just now; the pools try again."""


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


async def connect_with_retries[T](
    connect_once: Callable[[], Awaitable[T]],
    *,
    pace: Pace,
    attempts: int,
    backoff_s: float,
    what: str,
    exhausted: Callable[[str], Exception],
) -> T:
    """`connect_once`, paced, again after a doubling backoff while it raises RetryableError;
    raises `exhausted(why)` after `attempts` tries."""
    for attempt in range(attempts):
        await pace.wait()
        try:
            return await connect_once()
        except RetryableError as e:
            if attempt + 1 == attempts:
                log.warning("Sarvam rejected a new %s (%s)", what, e)
                break
            backoff = backoff_s * 2**attempt
            log.warning("Sarvam rejected a new %s (%s); retrying in %.2fs", what, e, backoff)
            await asyncio.sleep(backoff)
    raise exhausted(f"no Sarvam {what} after {attempts} attempts")


def refusal(
    status: int,
    *,
    what: str,
    auth: Callable[[str], Exception],
    other: Callable[[str], Exception],
) -> Exception:
    """The error for an HTTP status Sarvam answered an opening websocket with."""
    if status in AUTH_HTTP:
        return auth(f"Sarvam rejected the API subscription key (HTTP {status})")
    if status in _RETRYABLE_HTTP:
        return RetryableError(f"HTTP {status}")
    return other(f"Sarvam refused the {what} (HTTP {status})")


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
