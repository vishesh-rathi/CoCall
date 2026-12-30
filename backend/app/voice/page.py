"""The Output Media page's link to the backend (ADR 0015): what the Agent says goes out to the
page, and the page reports what it played.

Recall's bot loads the page as its camera and microphone. The page only plays the PCM it is
sent and obeys control messages; when to speak, pause or stop is decided here, in the backend.
One page connection per meeting is live: when the page reconnects, the newer one takes over.

Wire format, page-bound: text frames are JSON control (`{"type": "stop"}`, `{"type": "state",
"state": "speaking"}`); binary frames are a 4-byte big-endian segment number, then 16 kHz mono
signed 16-bit little-endian PCM. Backend-bound: JSON reports (`ready`, `playing`, `drained`,
`paused`, `stopped`, the last three with the samples of that segment played so far).
"""

import logging
import math
import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib.resources import files
from typing import Annotated, Literal, Protocol

from pydantic import Field, TypeAdapter, ValidationError

from app.core.lifetimes import MeetingLifetimes
from app.speech.model import BYTES_PER_SAMPLE, SAMPLE_RATE_HZ
from app.transcript.model import MeetingId

log = logging.getLogger(__name__)

_SUPERSEDED = 4001


class PageSocket(Protocol):
    """The page's websocket; Starlette's `WebSocket` is one."""

    async def send_text(self, data: str) -> None: ...

    async def send_bytes(self, data: bytes) -> None: ...

    async def receive_text(self) -> str: ...

    async def close(self, code: int = 1000) -> None: ...


class Control(StrEnum):
    STOP = "stop"
    """Fade out over a few ms and drop everything buffered."""
    PAUSE = "pause"
    """Fade out and keep the buffer; report `paused` once silent."""
    RESUME = "resume"
    """Go on from the start of the segment that was playing."""
    DUCK = "duck"
    """Lower the volume at once: someone may be about to interrupt."""
    UNDUCK = "unduck"
    CHIME = "chime"
    """The short sound that says the Agent is listening."""


class VoiceState(StrEnum):
    """What the page's tile says the Agent is doing."""

    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    MUTED = "muted"


type ReportKind = Literal["ready", "playing", "drained", "paused", "stopped"]


@dataclass(frozen=True, slots=True)
class PageReport:
    kind: Annotated[ReportKind, Field(validation_alias="type")]
    segment: Annotated[int, Field(ge=0)] | None = None
    samples: Annotated[int, Field(ge=0)] | None = None
    """For `drained`, `paused` and `stopped`: how much of `segment` has been heard."""


_REPORT = TypeAdapter(PageReport)

type OnReport = Callable[[MeetingId, PageReport], Awaitable[None]]
type OnState = Callable[[MeetingId, VoiceState], None]
"""Told each state the tile shows, e.g. to show it in the Panel too; must not wait."""


async def _log_report(meeting_id: MeetingId, report: PageReport) -> None:
    log.debug("Voice page of meeting %s: %s", meeting_id, report)


def _ignore_state(_meeting_id: MeetingId, _state: VoiceState) -> None:
    pass


_MAX_REPORT_CHARS = 1024
"""The page's reports are a few dozen characters of JSON; anything far longer is skipped unread."""


class VoicePages:
    """Every meeting's page connection in this process."""

    def __init__(
        self,
        on_report: OnReport = _log_report,
        on_state: OnState = _ignore_state,
        *,
        lifetimes: MeetingLifetimes,
    ) -> None:
        """What each meeting's tile shows lasts as long as the meeting in `lifetimes`."""
        self._on_report = on_report
        self._on_state = on_state
        self._sockets: dict[MeetingId, PageSocket] = {}
        self._states = lifetimes.keep(dict[MeetingId, VoiceState]())

    async def serve(self, meeting_id: MeetingId, socket: PageSocket) -> None:
        """Make `socket` the meeting's page and pass on its reports until it disconnects, which
        surfaces as the socket's own error. An older page connection is closed."""
        older = self._sockets.get(meeting_id)
        self._sockets[meeting_id] = socket
        try:
            if older is not None:
                log.info("Voice page of meeting %s reconnected; closing the older one", meeting_id)
                await _close_quietly(older)
            if self._sockets.get(meeting_id) is not socket:
                return
            await self._send_state(meeting_id, socket)
            while self._sockets.get(meeting_id) is socket:
                report = await socket.receive_text()
                if self._sockets.get(meeting_id) is socket:
                    await self._receive_report(meeting_id, report)
        finally:
            if self._sockets.get(meeting_id) is socket:
                del self._sockets[meeting_id]

    async def play(self, meeting_id: MeetingId, segment: int, pcm: bytes) -> bool:
        """Send PCM for the page to play after what it already has; False if no page is there."""
        frame = struct.pack(">I", segment) + pcm
        return await self._send(meeting_id, lambda socket: socket.send_bytes(frame))

    async def control(self, meeting_id: MeetingId, control: Control) -> bool:
        message = f'{{"type": "{control.value}"}}'
        return await self._send(meeting_id, lambda socket: socket.send_text(message))

    async def set_state(self, meeting_id: MeetingId, state: VoiceState) -> None:
        """Show `state` on the tile now, and to a page connecting later."""
        if self.state(meeting_id) is not state:
            try:
                self._on_state(meeting_id, state)
            except Exception:
                log.exception("Couldn't pass on meeting %s's voice state", meeting_id)
        self._states[meeting_id] = state
        socket = self._sockets.get(meeting_id)
        if socket is not None:
            await self._send(meeting_id, lambda s: self._send_state(meeting_id, s))

    def state(self, meeting_id: MeetingId) -> VoiceState:
        """What the tile shows now."""
        return self._states.get(meeting_id, VoiceState.IDLE)

    async def _send_state(self, meeting_id: MeetingId, socket: PageSocket) -> None:
        state = self.state(meeting_id)
        await socket.send_text(f'{{"type": "state", "state": "{state.value}"}}')

    async def _send(
        self, meeting_id: MeetingId, send: Callable[[PageSocket], Awaitable[None]]
    ) -> bool:
        socket = self._sockets.get(meeting_id)
        if socket is None:
            return False
        try:
            await send(socket)
        except Exception:
            # A page that went away mid-send reconnects by itself; until then nothing is heard.
            log.warning("Lost the voice page of meeting %s", meeting_id, exc_info=True)
            if self._sockets.get(meeting_id) is socket:
                del self._sockets[meeting_id]
            return False
        return True

    async def _receive_report(self, meeting_id: MeetingId, text: str) -> None:
        if len(text) > _MAX_REPORT_CHARS:
            log.warning(
                "Skipped a %d-character report from meeting %s's page", len(text), meeting_id
            )
            return
        try:
            report = _REPORT.validate_json(text)
        except ValidationError:
            log.warning("Skipped a malformed report from meeting %s's voice page", meeting_id)
            return
        await self._on_report(meeting_id, report)


async def _close_quietly(socket: PageSocket) -> None:
    try:
        await socket.close(_SUPERSEDED)
    except Exception:
        log.debug("The older voice page connection was already gone", exc_info=True)


@cache
def page_html() -> str:
    """The page itself: one file, no meeting data, no third-party scripts."""
    return files("app.voice").joinpath("assets/page.html").read_text(encoding="utf-8")


_TONE_HZ = 440.0
_TONE_AMPLITUDE = 0.25
_TONE_FADE_S = 0.01


def tone_pcm(seconds: float) -> bytes:
    """A soft 440 Hz tone with faded ends, as the page plays PCM: for checking a real call's
    voice path before anything else is built on it."""
    samples = int(SAMPLE_RATE_HZ * seconds)
    fade = max(1, int(SAMPLE_RATE_HZ * _TONE_FADE_S))
    peak = _TONE_AMPLITUDE * (2 ** (8 * BYTES_PER_SAMPLE - 1) - 1)

    def sample(n: int) -> int:
        envelope = min(1.0, n / fade, (samples - 1 - n) / fade)
        return round(peak * envelope * math.sin(2 * math.pi * _TONE_HZ * n / SAMPLE_RATE_HZ))

    return struct.pack(f"<{samples}h", *(sample(n) for n in range(samples)))
