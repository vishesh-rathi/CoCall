"""The only Sarvam STT adapter: realtime websocket streams and the rate-paced pool that opens them.

Protocol: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
"""

import asyncio
import base64
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

log = logging.getLogger(__name__)

MAX_KEYTERMS = 50
MAX_FRAME_BYTES = 16_000
"""Sarvam rejects a single audio_input frame above 500 ms (16,000 bytes at 16 kHz)."""

_CLOSE_RATE_LIMITED = 1003
_CLOSE_INACTIVE = 1008
_CLOSE_SERVER_ERROR = 1011
_RETRYABLE_CLOSES = frozenset({_CLOSE_RATE_LIMITED, _CLOSE_SERVER_ERROR})
_RETRYABLE_HTTP = frozenset({429, 500, 502, 503})
_AUTH_HTTP = frozenset({401, 403})
_END_TIMEOUT_S = 10.0

_QUERY = {
    "model": "saaras:v4",
    "language_code": "auto",
    "mode": "codemix",
    "endpointing": "manual",
    "stream_type": "simulated",
    "encoding": "linear16",
    "sample_rate": "16000",
}
"""Codemix keeps Hinglish readable; manual endpointing lets our own speech detection define
Utterance boundaries so their timestamps come from the bridge's packets."""


class SarvamError(Exception):
    pass


class SarvamAuthError(SarvamError):
    pass


class SarvamRejectedError(SarvamError):
    """Sarvam refused the connection parameters (close 4000): a bug on our side."""


class SarvamUnavailableError(SarvamError):
    """No stream could be opened after retrying rate-limit and server-error rejections."""


class SarvamStreamClosedError(SarvamError):
    pass


class _RetryableError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Final:
    utterance_idx: int
    text: str
    language: str | None


type FinalHandler = Callable[[Final], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class PoolTiming:
    open_spacing_s: float
    retry_backoff_s: float
    max_open_attempts: int


class SarvamStream:
    """One open realtime STT websocket. Finals are handed to `on_final` as they arrive."""

    def __init__(
        self, ws: ClientConnection, on_final: FinalHandler, on_closed: Callable[[], None]
    ) -> None:
        self._ws = ws
        self._on_final = on_final
        self._on_closed = on_closed
        self._next_idx = 0
        self._ending = False
        self._last_sent_at = _now()
        self.audio_duration_s: float | None = None
        self._reader = asyncio.create_task(self._read())

    @property
    def closed(self) -> bool:
        return self._reader.done()

    async def start_utterance(self) -> int:
        await self._send({"event": "speech_start"})
        idx = self._next_idx
        self._next_idx += 1
        return idx

    async def send_audio(self, pcm: bytes) -> None:
        for offset in range(0, len(pcm), MAX_FRAME_BYTES):
            frame = pcm[offset : offset + MAX_FRAME_BYTES]
            await self._send({"event": "audio_input", "audio": base64.b64encode(frame).decode()})

    async def end_utterance(self) -> None:
        await self._send({"event": "speech_end"})

    async def keep_alive_if_due(self, interval_s: float) -> None:
        if _now() - self._last_sent_at >= interval_s:
            await self._send({"event": "ping"})

    async def end(self) -> None:
        """Finish gracefully: Sarvam finalizes pending Utterances, then reports billed audio."""
        if self.closed:
            return
        self._ending = True
        try:
            await self._send({"event": "end"})
            await asyncio.wait_for(asyncio.shield(self._reader), _END_TIMEOUT_S)
        except SarvamStreamClosedError:
            pass
        except TimeoutError:
            log.warning("Sarvam did not close the stream within %ss of `end`", _END_TIMEOUT_S)
            await self._ws.close()
        await self._reader

    async def _send(self, message: dict[str, str]) -> None:
        try:
            await self._ws.send(json.dumps(message))
        except ConnectionClosed as e:
            raise SarvamStreamClosedError(str(e)) from e
        self._last_sent_at = _now()

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                await self._handle(json.loads(raw))
        except ConnectionClosed:
            pass
        finally:
            self._on_closed()
        self._log_close()

    async def _handle(self, message: dict[str, Any]) -> None:
        match message.get("event"):
            case "transcript.final":
                await self._on_final(
                    Final(
                        int(message["utterance_idx"]), str(message["text"]), message.get("language")
                    )
                )
            case "session.end":
                self.audio_duration_s = float(message.get("audio_duration_s") or 0.0)
            case "error":
                log.warning("Sarvam error %s: %s", message.get("code"), message.get("message"))
            case _:
                pass

    def _log_close(self) -> None:
        code = self._ws.close_code
        if self._ending or code == 1000:
            return
        if code == _CLOSE_INACTIVE:
            log.info("Sarvam closed an idle stream (1008, no audio for 60 s)")
            return
        log.warning("Sarvam closed a stream unexpectedly (code %s)", code)


class SarvamPool:
    """Opens streams at most `max_streams` at a time, paced apart, retrying burst rejections."""

    def __init__(self, url: str, api_key: str, max_streams: int, timing: PoolTiming) -> None:
        self._url = url
        self._api_key = api_key
        self._max_streams = max_streams
        self._timing = timing
        self._slots = asyncio.Semaphore(max_streams)
        self._pace = asyncio.Lock()
        self._next_open_at = 0.0

    async def open(self, on_final: FinalHandler, keyterms: Sequence[str] = ()) -> SarvamStream:
        if self._slots.locked():
            log.warning("Sarvam pool at its limit of %d streams; queueing", self._max_streams)
        await self._slots.acquire()
        try:
            ws = await self._connect_with_retries(keyterms)
        except BaseException:
            self._slots.release()
            raise
        return SarvamStream(ws, on_final, _once(self._slots.release))

    async def _connect_with_retries(self, keyterms: Sequence[str]) -> ClientConnection:
        timing = self._timing
        for attempt in range(timing.max_open_attempts):
            await self._wait_for_pace()
            try:
                return await self._connect(keyterms)
            except _RetryableError as e:
                backoff = timing.retry_backoff_s * 2**attempt
                log.warning("Sarvam rejected a new stream (%s); retrying in %.2fs", e, backoff)
                await asyncio.sleep(backoff)
        raise SarvamUnavailableError(f"no Sarvam stream after {timing.max_open_attempts} attempts")

    async def _wait_for_pace(self) -> None:
        async with self._pace:
            delay = self._next_open_at - _now()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_open_at = _now() + self._timing.open_spacing_s

    async def _connect(self, keyterms: Sequence[str]) -> ClientConnection:
        try:
            ws = await connect(
                self._stream_url(keyterms),
                additional_headers={"Api-Subscription-Key": self._api_key},
            )
        except InvalidStatus as e:
            raise _from_http_status(e.response.status_code) from e
        await _await_session_begin(ws)
        return ws

    def _stream_url(self, keyterms: Sequence[str]) -> str:
        query = dict(_QUERY)
        if keyterms:
            query["keyterms"] = json.dumps(list(keyterms[:MAX_KEYTERMS]), ensure_ascii=False)
        return f"{self._url}?{urlencode(query)}"


async def _await_session_begin(ws: ClientConnection) -> None:
    error_code: str | None = None
    try:
        while True:
            message: dict[str, Any] = json.loads(await ws.recv())
            match message.get("event"):
                case "session.begin":
                    return
                case "error":
                    error_code = str(message.get("code"))
                case _:
                    pass
    except ConnectionClosed as e:
        raise _from_close(e.rcvd.code if e.rcvd else None, error_code) from e


def _from_close(code: int | None, error_code: str | None) -> Exception:
    if error_code == "invalid_subscription_key":
        return SarvamAuthError("Sarvam rejected the API subscription key")
    if code in _RETRYABLE_CLOSES:
        return _RetryableError(f"close {code}")
    return SarvamRejectedError(f"Sarvam closed the stream on open (code {code}, {error_code})")


def _from_http_status(status: int) -> Exception:
    if status in _AUTH_HTTP:
        return SarvamAuthError(f"Sarvam rejected the API subscription key (HTTP {status})")
    if status in _RETRYABLE_HTTP:
        return _RetryableError(f"HTTP {status}")
    return SarvamRejectedError(f"Sarvam refused the stream (HTTP {status})")


def _once(callback: Callable[[], None]) -> Callable[[], None]:
    called = False

    def run() -> None:
        nonlocal called
        if not called:
            called = True
            callback()

    return run


def _now() -> float:
    return asyncio.get_running_loop().time()
