"""Sarvam realtime speech-to-text: websocket streams and the rate-paced pool that opens them.

Protocol: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
"""

import asyncio
import base64
import json
import logging
from collections.abc import Callable, Sequence
from typing import Self
from urllib.parse import urlencode

from pydantic import BaseModel, ValidationError
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from app.core.config import Settings
from app.core.logs import shape_of
from app.sarvam.connection import (
    AUTH_HTTP,
    RETRYABLE_HTTP,
    Pace,
    RetryableError,
    SarvamError,
    loop_seconds,
    open_websocket,
)
from app.speech.recognition import (
    DEFAULT_STREAM_TIMING,
    Final,
    FinalHandler,
    RecognitionError,
    RecognitionRefusedError,
    RecognitionStreamClosedError,
    StreamTiming,
)
from app.transcript.romanised import heard_language

log = logging.getLogger(__name__)

SARVAM_STT_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
MAX_FRAME_BYTES = 16_000
"""Sarvam rejects a single audio_input frame above 500 ms (16,000 bytes at 16 kHz)."""

_CLOSE_RATE_LIMITED = 1003
_CLOSE_INACTIVE = 1008
_CLOSE_SERVER_ERROR = 1011
_RETRYABLE_CLOSES = frozenset({_CLOSE_RATE_LIMITED, _CLOSE_SERVER_ERROR})

_QUERY = {
    "model": "saaras:v4",
    "language_code": "auto",
    "mode": "transcribe",
    "endpointing": "manual",
    "stream_type": "simulated",
    "encoding": "linear16",
    "sample_rate": "16000",
}
"""Transcribe mode writes every word in the script of the language spoken (the native text);
`sarvam.transliteration` gives its Latin-script twin. Manual endpointing lets our own speech
detection define Utterance boundaries so their timestamps come from the bridge's packets."""
_SAARAS_CODES = {"od-IN": "or-IN"}
"""Odia, as Sarvam's realtime speech-to-text alone names it."""


class SarvamSttError(SarvamError, RecognitionError):
    pass


class SarvamAuthError(SarvamSttError, RecognitionRefusedError):
    pass


class SarvamRejectedError(SarvamSttError):
    """Sarvam refused the connection parameters (close 4000): a bug on our side."""


class SarvamUnavailableError(SarvamSttError):
    """No stream could be opened after retrying rate-limit and server-error rejections."""


class SarvamStreamClosedError(SarvamSttError, RecognitionStreamClosedError):
    pass


class _Message(BaseModel):
    """Any message Sarvam sends; only the fields of the events we act on are read."""

    event: str
    utterance_idx: int | None = None
    text: str | None = None
    language: str | None = None
    language_confidence: float | None = None
    audio_duration_s: float | None = None
    code: str | None = None
    message: str | None = None


def _parse(raw: str | bytes) -> _Message | None:
    try:
        return _Message.model_validate_json(raw)
    except ValidationError as error:
        log.warning("Ignored an unrecognised Sarvam message: %s", shape_of(error))
        return None


class SarvamStream:
    """One open realtime STT websocket. Finals are handed to `on_final` as they arrive."""

    def __init__(
        self,
        ws: ClientConnection,
        on_final: FinalHandler,
        on_closed: Callable[[], None],
        reply_timeout_s: float = DEFAULT_STREAM_TIMING.reply_timeout_s,
    ) -> None:
        self._ws = ws
        self._reply_timeout_s = reply_timeout_s
        self._on_final = on_final
        self._on_closed = on_closed
        self._next_idx = 0
        self._ending = False
        self._last_sent_at = loop_seconds()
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
        if loop_seconds() - self._last_sent_at >= interval_s:
            await self._send({"event": "ping"})

    async def end(self) -> None:
        """Finish gracefully: Sarvam finalizes pending Utterances, then reports billed audio."""
        if self.closed:
            return
        self._ending = True
        try:
            await self._send({"event": "end"})
            await asyncio.wait_for(asyncio.shield(self._reader), self._reply_timeout_s)
        except SarvamStreamClosedError:
            pass
        except TimeoutError:
            log.warning(
                "Sarvam did not close the stream within %ss of `end`", self._reply_timeout_s
            )
            self.abort()
        await asyncio.gather(self._reader, return_exceptions=True)

    def abort(self) -> None:
        """Drop the connection now, without waiting for Sarvam: on cancellation, or when it
        stopped answering. Its pool slot is released here too: a reader cancelled before it
        first ran never reaches its own release (`on_closed` runs once)."""
        self._ending = True
        if not self._reader.done():
            self._reader.cancel()
        self._ws.transport.abort()
        self._on_closed()

    async def _send(self, message: dict[str, str]) -> None:
        try:
            await self._ws.send(json.dumps(message))
        except ConnectionClosed as e:
            raise SarvamStreamClosedError(str(e)) from e
        self._last_sent_at = loop_seconds()

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                if (message := _parse(raw)) is not None:
                    await self._handle(message)
        except ConnectionClosed:
            pass
        finally:
            self._on_closed()
        self._log_close()

    async def _handle(self, message: _Message) -> None:
        match message:
            case _Message(event="transcript.final", utterance_idx=int(idx), text=str(text)):
                language = heard_language(text, message.language)
                guessed = message.language_confidence is None
                await self._on_final(Final(idx, text, language, guessed))
            case _Message(event="session.end"):
                self.audio_duration_s = message.audio_duration_s or 0.0
            case _Message(event="error"):
                log.warning("Sarvam error %s: %s", message.code, message.message)
            case _Message(event="transcript.final"):
                log.warning("Ignored a Sarvam final without an utterance index or text")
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

    def __init__(self, url: str, api_key: str, max_streams: int, timing: StreamTiming) -> None:
        self._url = url
        self._api_key = api_key
        self._max_streams = max_streams
        self._timing = timing
        self._slots = asyncio.Semaphore(max_streams)
        self._pace = Pace(timing.open_spacing_s)
        self._waiting = 0

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(
            SARVAM_STT_URL,
            settings.sarvam_api_key.get_secret_value(),
            settings.sarvam_max_concurrent_streams,
            DEFAULT_STREAM_TIMING,
        )

    @property
    def contended(self) -> bool:
        """Someone is waiting for a stream: idle participants should give theirs up."""
        return self._waiting > 0

    async def open(
        self,
        on_final: FinalHandler,
        keyterms: Sequence[str] = (),
        on_closed: Callable[[], None] = lambda: None,
        *,
        language: str | None = None,
    ) -> SarvamStream:
        """`keyterms` (saaras:v4: at most 50, each at most 64 characters) bias the stream toward
        the meeting's names and jargon. `language` is the one spoken (`gu-IN`), detected if
        None. `on_closed` runs once the stream has closed, after its
        last final: no more will come. Raises SarvamUnavailableError when no stream frees up
        within `slot_wait_s` or none can be opened."""
        if self._slots.locked():
            log.warning("Sarvam pool at its limit of %d streams; queueing", self._max_streams)
        query = dict(_QUERY)
        if keyterms:
            query["keyterms"] = json.dumps(list(keyterms))
        if language is not None:
            query["language_code"] = _SAARAS_CODES.get(language, language)
        self._waiting += 1
        try:
            await asyncio.wait_for(self._slots.acquire(), self._timing.slot_wait_s)
        except TimeoutError as e:
            raise SarvamUnavailableError(
                f"no free Sarvam stream within {self._timing.slot_wait_s}s"
            ) from e
        finally:
            self._waiting -= 1
        try:
            ws = await self._connect_with_retries(f"{self._url}?{urlencode(query)}")
        except BaseException:
            self._slots.release()
            raise

        def closed() -> None:
            self._slots.release()
            on_closed()

        return SarvamStream(ws, on_final, _once(closed), self._timing.reply_timeout_s)

    async def hear(self, pcm: bytes, language: str, keyterms: Sequence[str] = ()) -> str:
        """The text of `pcm`, one piece of speech known to be in `language`, on a stream of its
        own; bounded by the caller. Raises SarvamError, at once if every stream is taken: live
        speech goes first."""
        if self._slots.locked():
            raise SarvamUnavailableError("every Sarvam stream is in use")
        heard: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        async def on_final(final: Final) -> None:
            if not heard.done():
                heard.set_result(final.text)

        def on_closed() -> None:
            if not heard.done():
                heard.set_exception(SarvamStreamClosedError("closed before its final"))

        stream = await self.open(on_final, keyterms, on_closed, language=language)
        try:
            await stream.start_utterance()
            await stream.send_audio(pcm)
            await stream.end_utterance()
            return await heard
        finally:
            heard.cancel()
            stream.abort()

    async def _connect_with_retries(self, url: str) -> ClientConnection:
        timing = self._timing
        for attempt in range(timing.max_open_attempts):
            await self._pace.wait()
            try:
                return await self._connect(url)
            except RetryableError as e:
                backoff = timing.retry_backoff_s * 2**attempt
                log.warning("Sarvam rejected a new stream (%s); retrying in %.2fs", e, backoff)
                await asyncio.sleep(backoff)
        raise SarvamUnavailableError(f"no Sarvam stream after {timing.max_open_attempts} attempts")

    async def _connect(self, url: str) -> ClientConnection:
        timeout_s = self._timing.reply_timeout_s
        ws = await open_websocket(
            url, self._api_key, refused=_from_http_status, open_timeout_s=timeout_s
        )
        try:
            async with asyncio.timeout(timeout_s):
                await _await_session_begin(ws)
        except TimeoutError as e:
            await ws.close()
            raise RetryableError(f"no session.begin within {timeout_s}s") from e
        except BaseException:
            await ws.close()
            raise
        return ws


async def _await_session_begin(ws: ClientConnection) -> None:
    error_code: str | None = None
    try:
        while True:
            message = _parse(await ws.recv())
            if message is None:
                continue
            if message.event == "session.begin":
                return
            if message.event == "error":
                error_code = message.code
    except ConnectionClosed as e:
        raise _from_close(e.rcvd.code if e.rcvd else None, error_code) from e


def _from_close(code: int | None, error_code: str | None) -> Exception:
    if error_code == "invalid_subscription_key":
        return SarvamAuthError("Sarvam rejected the API subscription key")
    if code in _RETRYABLE_CLOSES:
        return RetryableError(f"close {code}")
    return SarvamRejectedError(f"Sarvam closed the stream on open (code {code}, {error_code})")


def _from_http_status(status: int) -> Exception:
    if status in AUTH_HTTP:
        return SarvamAuthError(f"Sarvam rejected the API subscription key (HTTP {status})")
    if status in RETRYABLE_HTTP:
        return RetryableError(f"HTTP {status}")
    return SarvamRejectedError(f"Sarvam refused the stream (HTTP {status})")


def _once(callback: Callable[[], None]) -> Callable[[], None]:
    called = False

    def run() -> None:
        nonlocal called
        if not called:
            called = True
            callback()

    return run
