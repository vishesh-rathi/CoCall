"""In-process fake of Sarvam's realtime STT websocket (`/speech-to-text-realtime/ws`).

Mirrors the documented protocol: `session.begin` on connect, manual endpointing with
`speech_start` / `audio_input` / `speech_end`, `transcript.final` per utterance, `ping` /
`pong`, `end` → `session.end` with `audio_duration_s`, and close codes 1003 / 1008.
"""

import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

BYTES_PER_SECOND = 32_000
API_KEY = "test-key"


@dataclass
class Script:
    clip: bytes
    text: str
    language: str
    guessed_as: str | None = None
    """What it hears when left to detect the language, falling back on English unsure."""


@dataclass
class FakeConnection:
    query: dict[str, str]
    headers: dict[str, str]
    opened_at: float
    rejected: bool = False
    closed_at: float | None = None
    events: list[str] = field(default_factory=list[str])
    utterances: list[bytearray] = field(default_factory=list[bytearray])

    @property
    def audio(self) -> bytes:
        return b"".join(self.utterances)


class FakeSarvam:
    def __init__(self) -> None:
        self.url = ""
        self.connections: list[FakeConnection] = []
        self.max_concurrent = 0
        self.inactivity_timeout_s: float | None = None
        self.crash_once_after_bytes: int | None = None
        self.garbled_before_finals = False
        self.crash_at_first_speech_end = False
        """Close (1011) on the first `speech_end`, without its final."""
        self.answers_before_failing: int | None = None
        """Close (1011) on every `speech_end` after this many were answered."""
        self.withhold_finals = False
        """Never answer `speech_end` with a final, keeping the stream open."""
        self._scripts: list[Script] = []
        self._rejections_left = 0
        self._open = 0

    def script(self, clip: bytes, text: str, language: str = "hi-IN") -> None:
        self._scripts.append(Script(clip, text, language))

    def script_unrecognised(self, clip: bytes, text: str, language: str, *, guessed: str) -> None:
        """Speech it transcribes as `text` only if told its `language`; `guessed` otherwise."""
        self._scripts.append(Script(clip, text, language, guessed_as=guessed))

    def reject_next(self, count: int) -> None:
        self._rejections_left = count

    @property
    def accepted(self) -> list[FakeConnection]:
        return [c for c in self.connections if not c.rejected]

    async def handle(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        query = {k: v[0] for k, v in parse_qs(urlsplit(ws.request.path).query).items()}
        headers = {k.lower(): v for k, v in ws.request.headers.raw_items()}
        conn = FakeConnection(query, headers, asyncio.get_running_loop().time())
        self.connections.append(conn)
        if headers.get("api-subscription-key") != API_KEY:
            conn.rejected = True
            await _send(
                ws,
                {
                    "event": "error",
                    "code": "invalid_subscription_key",
                    "is_fatal": True,
                    "message": "Invalid API subscription key",
                    "status_code": 401,
                },
            )
            await ws.close(1003, "invalid subscription key")
            return
        if self._rejections_left > 0:
            self._rejections_left -= 1
            conn.rejected = True
            await ws.close(1003, "rate limit exceeded")
            return
        self._open += 1
        self.max_concurrent = max(self.max_concurrent, self._open)
        try:
            await self._serve(ws, conn)
        finally:
            self._open -= 1
            conn.closed_at = asyncio.get_running_loop().time()

    async def _serve(self, ws: ServerConnection, conn: FakeConnection) -> None:
        await _send(ws, {"event": "session.begin", "request_id": "req-1", "config": {}})
        current: bytearray | None = None
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), self.inactivity_timeout_s)
            except TimeoutError:
                await self._close_inactive(ws, conn)
                return
            except ConnectionClosed:
                return
            message: dict[str, Any] = json.loads(raw)
            event = str(message["event"])
            conn.events.append(event)
            match event:
                case "speech_start":
                    current = bytearray()
                    conn.utterances.append(current)
                case "audio_input":
                    assert current is not None, "audio sent outside an utterance"
                    current.extend(base64.b64decode(message["audio"]))
                    if self._should_crash(len(current)):
                        await ws.close(1011, "internal error")
                        return
                case "speech_end":
                    assert current is not None
                    if self.crash_at_first_speech_end:
                        self.crash_at_first_speech_end = False
                        await ws.close(1011, "internal error")
                        return
                    if self.answers_before_failing is not None:
                        if self.answers_before_failing == 0:
                            await ws.close(1011, "internal error")
                            return
                        self.answers_before_failing -= 1
                    if self.withhold_finals:
                        current = None
                        continue
                    await self._send_final(ws, conn, bytes(current))
                    current = None
                case "ping":
                    await _send(ws, {"event": "pong"})
                case "end":
                    await self._send_session_end(ws, conn)
                    await ws.close(1000)
                    return
                case _:
                    raise AssertionError(f"unexpected client event {event}")

    def _should_crash(self, received: int) -> bool:
        if self.crash_once_after_bytes is None or received < self.crash_once_after_bytes:
            return False
        self.crash_once_after_bytes = None
        return True

    async def _send_final(self, ws: ServerConnection, conn: FakeConnection, audio: bytes) -> None:
        idx = len(conn.utterances) - 1
        script = next((s for s in self._scripts if s.clip in audio), None)
        if self.garbled_before_finals:
            await ws.send("{not json")
            await _send(ws, {"event": "transcript.final", "text": "no index"})
            await _send(ws, {"event": "transcript.final", "utterance_idx": "x", "text": "bad"})
        if script and script.guessed_as and conn.query.get("language_code") != script.language:
            await _send(
                ws,
                {
                    "event": "transcript.final",
                    "utterance_idx": idx,
                    "text": script.guessed_as,
                    "language": "en-IN",
                    "language_confidence": None,
                },
            )
            return
        await _send(
            ws,
            {
                "event": "transcript.final",
                "utterance_idx": idx,
                "text": script.text if script else "",
                "language": script.language if script else "en-IN",
                "language_confidence": "0.9",
            },
        )

    async def _send_session_end(self, ws: ServerConnection, conn: FakeConnection) -> None:
        seconds = len(conn.audio) / BYTES_PER_SECOND
        await _send(
            ws, {"event": "session.end", "request_id": "req-1", "audio_duration_s": str(seconds)}
        )

    async def _close_inactive(self, ws: ServerConnection, conn: FakeConnection) -> None:
        conn.events.append("<inactivity_timeout>")
        await _send(
            ws,
            {
                "event": "error",
                "code": "inactivity_timeout",
                "is_fatal": True,
                "message": "No audio received for 60 seconds",
                "status_code": 408,
            },
        )
        await self._send_session_end(ws, conn)
        await ws.close(1008, "inactivity timeout")


async def _send(ws: ServerConnection, payload: dict[str, Any]) -> None:
    await ws.send(json.dumps(payload))


@asynccontextmanager
async def running_fake_sarvam() -> AsyncGenerator[FakeSarvam]:
    fake = FakeSarvam()
    async with serve(fake.handle, "127.0.0.1", 0) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        fake.url = f"ws://127.0.0.1:{port}/speech-to-text-realtime/ws"
        yield fake
