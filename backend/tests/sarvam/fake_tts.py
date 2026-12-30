"""In-process fake of Sarvam's streaming TTS websockets (`/text-to-speech/ws`, and
`/voices/clone/ws` for cloned voices at `cloned_url`).

Mirrors the documented protocol: header auth (403 otherwise), `config` first, `text` buffered
until `flush`, then base64 `audio` messages and an `event` with `event_type: final`; `ping`
gets no reply; an idle socket gets error 408 and a normal close; bursts are closed with 1003.
The audio for a flush is the buffered text's UTF-8 bytes, so tests can check what was spoken.
"""

import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

API_KEY = "test-key"


@dataclass
class FakeTtsConnection:
    query: dict[str, str]
    headers: dict[str, str]
    path: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    closed: bool = False
    rejected: bool = False

    @property
    def types(self) -> list[str]:
        return [str(m["type"]) for m in self.messages]

    @property
    def texts(self) -> list[str]:
        return [str(m["data"]["text"]) for m in self.messages if m["type"] == "text"]


class FakeSarvamTts:
    def __init__(self) -> None:
        self.url = ""
        self.cloned_url = ""
        self.connections: list[FakeTtsConnection] = []
        self.http_rejections: list[int] = []
        """Statuses to refuse the next upgrades with, in order."""
        self.close_rejections = 0
        """How many of the next accepted sockets to close with 1003 right after their config."""
        self.chunk_bytes = 4
        self.first_audio_delay_s = 0.0
        self.chunk_delay_s = 0.0
        self.inactivity_timeout_s: float | None = None
        self.unknown_before_audio = False
        self.error_on_flush: int | None = None
        self.silent = False
        """Never answer a flush."""
        self.refused_voices: set[str] = set()
        """Speakers or cloned voice IDs whose config gets error 422, as unknown ones do."""

    @property
    def accepted(self) -> list[FakeTtsConnection]:
        return [c for c in self.connections if not c.rejected]

    @property
    def open_count(self) -> int:
        return sum(1 for c in self.accepted if not c.closed)

    def process_request(self, ws: ServerConnection, request: Request) -> Response | None:
        if request.headers.get("Api-Subscription-Key") != API_KEY:
            return _refuse(HTTPStatus.FORBIDDEN)
        if self.http_rejections:
            return _refuse(HTTPStatus(self.http_rejections.pop(0)))
        return None

    async def handle(self, ws: ServerConnection) -> None:
        assert ws.request is not None
        query = {k: v[0] for k, v in parse_qs(urlsplit(ws.request.path).query).items()}
        headers = {k.lower(): v for k, v in ws.request.headers.raw_items()}
        conn = FakeTtsConnection(query, headers, urlsplit(ws.request.path).path)
        self.connections.append(conn)
        try:
            await self._serve(ws, conn)
        finally:
            conn.closed = True

    async def _serve(self, ws: ServerConnection, conn: FakeTtsConnection) -> None:
        buffer: list[str] = []
        # Each connection keeps the timeout it opened with, as Sarvam's does.
        idle_timeout_s = self.inactivity_timeout_s
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), idle_timeout_s)
            except TimeoutError:
                await _send(ws, "error", {"message": "idle for 60 seconds", "code": 408})
                await ws.close(1000)
                return
            except ConnectionClosed:
                return
            message: dict[str, Any] = json.loads(raw)
            conn.messages.append(message)
            match message["type"]:
                case "config":
                    assert len(conn.messages) == 1, "config must be the first message"
                    if self.close_rejections > 0:
                        self.close_rejections -= 1
                        conn.rejected = True
                        await ws.close(1003, "rate limit exceeded")
                        return
                    data = message["data"]
                    if {data.get("speaker"), data.get("voice_id")} & self.refused_voices:
                        conn.rejected = True
                        await _send(ws, "error", {"message": "400: Voice not found.", "code": 422})
                case "text":
                    assert conn.messages[0]["type"] == "config"
                    buffer.append(str(message["data"]["text"]))
                case "flush":
                    text, buffer = "".join(buffer), []
                    if not await self._synthesise(ws, text):
                        return
                case "ping":
                    pass
                case other:
                    raise AssertionError(f"unexpected client message {other}")

    async def _synthesise(self, ws: ServerConnection, text: str) -> bool:
        if self.silent:
            return True
        if self.error_on_flush is not None:
            await _send(ws, "error", {"message": "refused", "code": self.error_on_flush})
            return True
        if self.unknown_before_audio:
            await ws.send("{not json")
            await ws.send(json.dumps({"type": "mystery", "data": {}}))
            await _send(ws, "event", {"event_type": "started"})
        await asyncio.sleep(self.first_audio_delay_s)
        pcm = text.encode()
        try:
            for offset in range(0, len(pcm), self.chunk_bytes):
                chunk = pcm[offset : offset + self.chunk_bytes]
                audio = {"request_id": "req-1", "content_type": "audio/pcm"}
                await _send(ws, "audio", {**audio, "audio": base64.b64encode(chunk).decode()})
                await asyncio.sleep(self.chunk_delay_s)
            await _send(ws, "event", {"event_type": "final"})
        except ConnectionClosed:
            return False
        return True


def _refuse(status: HTTPStatus) -> Response:
    body = status.phrase.encode()
    return Response(
        status.value, status.phrase, Headers([("Content-Length", str(len(body)))]), body
    )


async def _send(ws: ServerConnection, kind: Literal["audio", "event", "error"], data: Any) -> None:
    await ws.send(json.dumps({"type": kind, "data": data}))


@asynccontextmanager
async def running_fake_sarvam_tts() -> AsyncGenerator[FakeSarvamTts]:
    fake = FakeSarvamTts()
    async with serve(fake.handle, "127.0.0.1", 0, process_request=fake.process_request) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        fake.url = f"ws://127.0.0.1:{port}/text-to-speech/ws"
        fake.cloned_url = f"ws://127.0.0.1:{port}/voices/clone/ws"
        yield fake
