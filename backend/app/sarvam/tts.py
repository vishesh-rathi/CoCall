"""Sarvam Bulbul streaming text-to-speech: websocket streams, the voices they speak in, and the
per-meeting pool that keeps them warm (ADR 0015).

A voice is a Bulbul v4 Flash persona (`shubh_enhi_companion`) or a voice cloned in the Sarvam
workspace (`svc-<uuid>`). Cloned voices speak through Instant Voice Cloning's websocket, whose
wire protocol is Bulbul's with another path and config.

Protocol: https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket
Cloned voices: https://docs.sarvam.ai/api/api-guides-tutorials/voice-cloning/how-to/websocket-streaming
"""

import asyncio
import json
import logging
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlencode
from uuid import UUID

from pydantic import Base64Bytes, BaseModel, Field, TypeAdapter, ValidationError
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed
from websockets.protocol import State

from app.core.config import Settings
from app.core.logs import shape_of
from app.sarvam.connection import (
    AUTH_HTTP,
    Pace,
    RetryableError,
    SarvamError,
    connect_with_retries,
    open_websocket,
    refusal,
)
from app.speech.model import loop_seconds
from app.transcript.model import MeetingId, indian_language

log = logging.getLogger(__name__)

SARVAM_TTS_URL = "wss://api.sarvam.ai/text-to-speech/ws"
SARVAM_CLONED_TTS_URL = "wss://api.sarvam.ai/voices/clone/ws"
SAMPLE_RATE = 16_000
"""Recall's output audio rate; Bulbul sends 16-bit mono PCM (`linear16`) at it."""

_QUERY = {"model": "bulbul:v4-flash", "send_completion_event": "true"}
"""`bulbul:v3` is still Sarvam's default model, so the model is always named."""
_CLONED_QUERY = {"send_completion_event": "true"}
_PACE = 1.0
_TEMPERATURE = 0.6
_MAX_TEXT_CHARS = 2_500
"""Sarvam refuses a single `text` message longer than this."""
_OPEN_SETTLE_S = 0.2
"""Bulbul sends nothing on open, so a burst rejection (close 1003) or a refused config only
shows in the first moments after the config is sent."""
_CLOSE_TIMEOUT_S = 1.0
_WARM_STREAMS = 2
"""One stream to speak with plus a spare, since abandoning an answer means closing its stream."""

_NO_MEETING = UUID(int=0)
"""What a stream opened for no meeting (`synthesize`) is filed under."""

_CLOSE_RATE_LIMITED = 1003
_RETRYABLE_CLOSES = frozenset({1001, 1006, 1011, _CLOSE_RATE_LIMITED})
_OUT_OF_CREDITS = 402
_VOICE_REFUSED = 422
"""Sarvam's code for a config it can't use, such as a speaker or cloned voice it doesn't know."""

_FALLBACK_LANGUAGE = "en-IN"
_ENHI_SPEAKER = "shubh_enhi_companion"
_DEFAULT_SPEAKERS: Mapping[str, str] = {
    # One Hindi-English voice for both, so Hinglish and English sound like the same person.
    "hi-IN": _ENHI_SPEAKER,
    "en-IN": _ENHI_SPEAKER,
    "bn-IN": "roopa_bn_conversational",
    "gu-IN": "pooja_gu_conversational",
    "kn-IN": "chetan_kn_conversation",
    "mr-IN": "nilesh_mr_conversation",
    "pa-IN": "anand_pa_conversation",
    "ta-IN": "gokul_ta_narration",
    "te-IN": "kavitha_te_conversation",
    # Bulbul v4 Flash has no Malayalam or Odia voices; they borrow the Hindi-English one.
    "ml-IN": _ENHI_SPEAKER,
    "od-IN": _ENHI_SPEAKER,
}
"""A voice for each language `bulbul:v4-flash` speaks."""
_SPEAKER_NAME = re.compile(r"[a-z]+(?:_[a-z]+)+")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_CLONED_VOICE_ID = re.compile(f"svc-{_UUID}")
_BARE_UUID = re.compile(_UUID)
_CLONED_PREFIX = "svc-"


class SarvamTtsError(SarvamError):
    pass


class SarvamTtsAuthError(SarvamTtsError):
    pass


class SarvamTtsCreditsError(SarvamTtsError):
    """The Sarvam account is out of credits (402)."""


class SarvamTtsVoiceError(SarvamTtsError):
    """Sarvam refused the voice: no such Bulbul speaker, or no such cloned voice here."""


class SarvamTtsUnavailableError(SarvamTtsError):
    """No stream could be opened after retrying rate-limit and server-error rejections."""


class SarvamTtsClosedError(SarvamTtsError):
    """Sarvam closed the stream while it was in use."""


@dataclass(frozen=True, slots=True)
class TtsTiming:
    """How TTS streams are opened, kept alive and waited on."""

    open_spacing_s: float = 0.3
    retry_backoff_s: float = 0.5
    max_open_attempts: int = 5
    open_timeout_s: float = 10.0
    keepalive_s: float = 20.0
    """Sarvam closes a TTS socket idle for 60 s unless it is pinged."""
    first_audio_timeout_s: float = 5.0
    """How long a sentence may wait for its first audio before synthesis counts as failed."""


@dataclass(frozen=True, slots=True)
class Voice:
    language_code: str
    speaker: str
    """A Bulbul v4 Flash persona, or a cloned voice's ID (`svc-<uuid>`)."""

    @property
    def cloned(self) -> bool:
        return self.speaker.startswith(_CLONED_PREFIX)


def speaker_id(value: str, setting: str = "VOICE_SPEAKER") -> str:
    """A Bulbul persona name as it is, or a cloned voice's ID as Sarvam names it (`svc-<uuid>`;
    a bare UUID gets the prefix). Raises ValueError, naming `setting`, for anything else."""
    trimmed = value.strip()
    lowered = trimmed.lower()
    if _BARE_UUID.fullmatch(lowered):
        return f"{_CLONED_PREFIX}{lowered}"
    if _CLONED_VOICE_ID.fullmatch(lowered) or _SPEAKER_NAME.fullmatch(trimmed):
        return lowered if lowered.startswith(_CLONED_PREFIX) else trimmed
    raise ValueError(
        f"{setting}: {value!r} is neither a Bulbul v4 Flash speaker (such as "
        f"simran_enhi_companion) nor a Sarvam cloned voice ID (svc-<uuid>)"
    )


class Voices:
    """The voice for each language: the chosen defaults, or `VOICE_SPEAKER` for all of them,
    with `VOICE_SPEAKERS` overrides per language. A voice Sarvam refuses gives way to the
    default for its language for the rest of the process."""

    def __init__(self, overrides: Mapping[str, str] | None = None, speaker: str = "") -> None:
        speakers = dict(_DEFAULT_SPEAKERS)
        if speaker.strip():
            speakers = dict.fromkeys(speakers, speaker_id(speaker))
        for language, chosen in (overrides or {}).items():
            code = _supported_code(language)
            if code is None:
                raise ValueError(
                    f"VOICE_SPEAKERS: Bulbul doesn't speak {language!r}; "
                    f"use one of {', '.join(_DEFAULT_SPEAKERS)}"
                )
            speakers[code] = speaker_id(chosen, "VOICE_SPEAKERS")
        self._speakers = speakers
        self._refused: set[str] = set()

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(settings.voice_speakers, settings.voice_speaker)

    def for_language(self, language: str | None) -> Voice:
        """The voice for a language tag such as `hi` or `hi-IN`; English for any other."""
        code = _supported_code(language) or _FALLBACK_LANGUAGE
        speaker = self._speakers[code]
        if speaker in self._refused:
            speaker = _DEFAULT_SPEAKERS[code]
        return Voice(code, speaker)

    def refuse(self, voice: Voice, why: str) -> Voice | None:
        """Sarvam refused `voice`: the default for its language from now on, or None if it was
        the default."""
        default = _DEFAULT_SPEAKERS[voice.language_code]
        if voice.speaker == default:
            return None
        if voice.speaker not in self._refused:
            self._refused.add(voice.speaker)
            log.error(
                "Sarvam refused the configured voice %r (%s); speaking in %r instead. Set "
                "VOICE_SPEAKER to a Bulbul v4 Flash speaker or a cloned voice in this workspace",
                voice.speaker,
                why[:200],
                default,
            )
        return Voice(voice.language_code, default)


def _supported_code(language: str | None) -> str | None:
    code = indian_language(language)
    return code if code in _DEFAULT_SPEAKERS else None


@dataclass(frozen=True, slots=True)
class AudioFrame:
    """16 kHz 16-bit mono PCM for one segment of speech."""

    segment_id: str
    pcm: bytes


class _AudioData(BaseModel):
    audio: Base64Bytes
    content_type: str | None = None


class _Audio(BaseModel):
    type: Literal["audio"]
    data: _AudioData


class _EventData(BaseModel):
    event_type: str


class _Event(BaseModel):
    type: Literal["event"]
    data: _EventData


class _ErrorData(BaseModel):
    message: str = ""
    code: int | str | None = None


class _Error(BaseModel):
    type: Literal["error"]
    data: _ErrorData


type _Message = _Audio | _Event | _Error
_MESSAGE: TypeAdapter[_Message] = TypeAdapter(
    Annotated[_Audio | _Event | _Error, Field(discriminator="type")]
)


def _parse(raw: str | bytes) -> _Message | None:
    try:
        return _MESSAGE.validate_json(raw)
    except ValidationError as error:
        log.warning("Ignored an unrecognised Sarvam TTS message: %s", shape_of(error))
        return None


def _from_error(data: _ErrorData) -> SarvamTtsError:
    code = _status(data.code)
    if code in AUTH_HTTP:
        return SarvamTtsAuthError(f"Sarvam rejected the API subscription key ({code})")
    if code == _OUT_OF_CREDITS:
        log.error("Sarvam is OUT OF CREDITS (402): the Agent cannot speak until it is topped up")
        return SarvamTtsCreditsError("Sarvam is out of credits (402)")
    if code == _VOICE_REFUSED:
        return SarvamTtsVoiceError(f"Sarvam TTS error {data.code}: {data.message}")
    return SarvamTtsError(f"Sarvam TTS error {data.code}: {data.message}")


def _status(code: int | str | None) -> int | None:
    if isinstance(code, int):
        return code
    return int(code) if code is not None and code.isdigit() else None


def _pieces(text: str) -> list[str]:
    return [text[i : i + _MAX_TEXT_CHARS] for i in range(0, len(text), _MAX_TEXT_CHARS)]


def _log_spoken(segment_id: str, first_audio_s: float | None, characters: int) -> None:
    log.info(
        "Spoke segment %s: first audio after %s, %d characters billed",
        segment_id,
        "none" if first_audio_s is None else f"{first_audio_s * 1000:.0f} ms",
        characters,
    )


class TtsStream:
    """One open Bulbul websocket in one voice. Speaks one segment at a time; pings itself while
    idle so Sarvam doesn't close it."""

    def __init__(
        self,
        ws: ClientConnection,
        voice: Voice,
        timing: TtsTiming,
        on_closed: Callable[["TtsStream"], None] = lambda _: None,
    ) -> None:
        self._ws = ws
        self._timing = timing
        self._on_closed = on_closed
        self.voice = voice
        self._segment: str | None = None
        self._closing = False
        self._last_sent_at = loop_seconds()
        self._watcher = asyncio.create_task(self._watch())

    @property
    def closed(self) -> bool:
        return self._closing or self._ws.state is not State.OPEN

    @property
    def busy(self) -> bool:
        """A segment was started and hasn't reached its final: its audio may still arrive."""
        return self._segment is not None

    async def speak(self, segment_id: str, text: str) -> AsyncIterator[AudioFrame]:
        """Synthesise `text` now, yielding its audio until Sarvam's `final` for it. Ends early,
        without error, once `close()` is called. Raises SarvamTtsError if Sarvam refuses it,
        closes the stream, or sends no audio within `first_audio_timeout_s`."""
        started_at = loop_seconds()
        await self._request(segment_id, text)
        first_audio_s: float | None = None
        while (message := await self._receive(segment_id)) is not None:
            match message:
                case _Audio():
                    if first_audio_s is None:
                        first_audio_s = loop_seconds() - started_at
                    yield AudioFrame(segment_id, message.data.audio)
                case _Event(data=_EventData(event_type="final")):
                    self._segment = None
                    _log_spoken(segment_id, first_audio_s, len(text))
                    return
                case _Error():
                    raise _from_error(message.data)
                case _Event():
                    pass

    async def _request(self, segment_id: str, text: str) -> None:
        if self._segment is not None:
            raise RuntimeError(f"TTS stream is still speaking segment {self._segment}")
        if self.closed:
            raise SarvamTtsClosedError("the TTS stream is closed")
        self._segment = segment_id
        for piece in _pieces(text):
            await self._send({"type": "text", "data": {"text": piece}})
        await self._send({"type": "flush"})

    async def close(self) -> None:
        """Close now, abandoning any audio still in flight: Bulbul has no cancel message."""
        if not self._closing:
            self._closing = True
            await self._ws.close()
        await asyncio.gather(self._watcher, return_exceptions=True)

    async def _receive(self, segment_id: str) -> _Message | None:
        timeout_s = self._timing.first_audio_timeout_s
        while not self._closing:
            try:
                async with asyncio.timeout(timeout_s):
                    raw = await self._ws.recv()
            except TimeoutError as e:
                raise SarvamTtsError(
                    f"no audio from Sarvam within {timeout_s}s for segment {segment_id}"
                ) from e
            except ConnectionClosed as e:
                if self._closing:
                    return None
                raise SarvamTtsClosedError(f"Sarvam closed the TTS stream ({e.rcvd})") from e
            if self._closing:
                return None
            if (message := _parse(raw)) is not None:
                return message
        return None

    async def _send(self, message: dict[str, Any]) -> None:
        try:
            await self._ws.send(json.dumps(message))
        except ConnectionClosed as e:
            raise SarvamTtsClosedError(str(e)) from e
        self._last_sent_at = loop_seconds()

    async def _watch(self) -> None:
        try:
            while True:
                due_in = self._last_sent_at + self._timing.keepalive_s - loop_seconds()
                if due_in <= 0:
                    await self._send({"type": "ping"})
                    continue
                try:
                    await asyncio.wait_for(self._ws.wait_closed(), due_in)
                    return
                except TimeoutError:
                    continue
        except SarvamTtsClosedError:
            pass
        finally:
            self._log_close()
            self._on_closed(self)

    def _log_close(self) -> None:
        if self._closing:
            return
        code = self._ws.close_code
        if code == 1000:
            log.info("Sarvam closed a TTS stream (1000, idle or finished)")
            return
        log.warning("Sarvam closed a TTS stream unexpectedly (code %s)", code)


_REMEMBERED_RELEASED = 1_000
"""A late stream comes within seconds of its meeting's release, not a thousand meetings later."""


@dataclass(eq=False)
class _Meeting:
    voice: Voice
    idle: list[TtsStream] = field(default_factory=list[TtsStream])
    retired: list[TtsStream] = field(default_factory=list[TtsStream])
    """Warm streams in a voice the meeting no longer speaks, closed by the next refill."""
    leased: int = 0
    refill: asyncio.Task[None] | None = None

    @property
    def idle_wanted(self) -> int:
        return max(_WARM_STREAMS - self.leased, 1)


class TtsPool:
    """Keeps each meeting with voice on two warm streams in its current voice, opened at a
    rate Sarvam accepts. A stream left mid-segment is closed when its lease ends, and the spare
    takes over while a new one opens."""

    def __init__(
        self,
        api_key: str,
        timing: TtsTiming,
        voices: Voices,
        url: str = SARVAM_TTS_URL,
        cloned_url: str = SARVAM_CLONED_TTS_URL,
    ) -> None:
        self._url = f"{url}?{urlencode(_QUERY)}"
        self._cloned_url = f"{cloned_url}?{urlencode(_CLONED_QUERY)}"
        self._api_key = api_key
        self._timing = timing
        self._voices = voices
        self._meetings: dict[MeetingId, _Meeting] = {}
        self._released: dict[MeetingId, None] = {}
        """The latest meetings released, in order: none is kept warm again."""
        self._pace = Pace(timing.open_spacing_s)

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(
            settings.sarvam_api_key.get_secret_value(), TtsTiming(), Voices.from_settings(settings)
        )

    def keep_warm(self, meeting_id: MeetingId, language: str | None) -> None:
        """Start (or retarget) warm streams for a meeting in the voice for `language`."""
        self._meeting(meeting_id, language)

    @asynccontextmanager
    async def stream(
        self, meeting_id: MeetingId, language: str | None
    ) -> AsyncGenerator[TtsStream]:
        """A stream in the voice for `language`, warm if one is ready. Keeps the meeting warm
        until `release`. Raises SarvamTtsError if none can be opened."""
        meeting = self._meeting(meeting_id, language)
        stream = self._take_idle(meeting)
        if stream is None:
            stream = await self._open(meeting_id, meeting.voice)
        meeting.leased += 1
        self._refill_soon(meeting_id)
        try:
            yield stream
        finally:
            meeting.leased -= 1
            await self._give_back(meeting_id, meeting, stream)

    async def synthesize(self, language: str | None, text: str) -> bytes:
        """All of `text`'s audio in the voice for `language`, on a stream of its own that is
        closed afterwards: for short phrases kept ready, never for a meeting's answers."""
        voice = self._voices.for_language(language)
        stream = await self._open(_NO_MEETING, voice)
        try:
            return b"".join([frame.pcm async for frame in stream.speak("phrase", text)])
        finally:
            await stream.close()

    async def release(self, meeting_id: MeetingId) -> None:
        """Close a meeting's warm streams; streams it still holds close when their lease ends."""
        self._released[meeting_id] = None
        if len(self._released) > _REMEMBERED_RELEASED:
            del self._released[next(iter(self._released))]
        meeting = self._meetings.pop(meeting_id, None)
        if meeting is None:
            return
        if meeting.refill is not None:
            meeting.refill.cancel()
            await asyncio.gather(meeting.refill, return_exceptions=True)
        idle, meeting.idle = [*meeting.idle, *meeting.retired], []
        meeting.retired = []
        await asyncio.gather(*(s.close() for s in idle))

    async def aclose(self) -> None:
        await asyncio.gather(*(self.release(m) for m in list(self._meetings)))

    def _meeting(self, meeting_id: MeetingId, language: str | None) -> _Meeting:
        voice = self._voices.for_language(language)
        if meeting_id in self._released:
            # The call is over: a last stream is opened and closed after use, nothing kept warm.
            return _Meeting(voice)
        meeting = self._meetings.get(meeting_id)
        if meeting is None:
            meeting = self._meetings[meeting_id] = _Meeting(voice)
        elif meeting.voice != voice:
            meeting.voice = voice
            meeting.retired.extend(meeting.idle)
            meeting.idle = []
        self._refill_soon(meeting_id)
        return meeting

    def _take_idle(self, meeting: _Meeting) -> TtsStream | None:
        while meeting.idle:
            stream = meeting.idle.pop(0)
            if not stream.closed:
                return stream
        return None

    async def _give_back(self, meeting_id: MeetingId, meeting: _Meeting, stream: TtsStream) -> None:
        current = self._meetings.get(meeting_id) is meeting
        reusable = not (stream.busy or stream.closed) and stream.voice == meeting.voice
        if current and reusable and len(meeting.idle) < _WARM_STREAMS:
            meeting.idle.insert(0, stream)
        else:
            await stream.close()
        if current:
            self._refill_soon(meeting_id)

    def _refill_soon(self, meeting_id: MeetingId) -> None:
        meeting = self._meetings.get(meeting_id)
        if meeting is None or (meeting.refill is not None and not meeting.refill.done()):
            return
        meeting.refill = asyncio.create_task(self._refill(meeting_id, meeting))

    async def _refill(self, meeting_id: MeetingId, meeting: _Meeting) -> None:
        while self._meetings.get(meeting_id) is meeting:
            retired, meeting.retired = meeting.retired, []
            await asyncio.gather(*(s.close() for s in retired))
            meeting.idle = [s for s in meeting.idle if not s.closed]
            if len(meeting.idle) >= meeting.idle_wanted:
                return
            voice = meeting.voice
            try:
                stream = await self._open(meeting_id, voice)
            except SarvamTtsError as e:
                log.warning("Couldn't keep a TTS stream warm for meeting %s: %s", meeting_id, e)
                return
            if self._meetings.get(meeting_id) is not meeting or meeting.voice != voice:
                await stream.close()
                continue
            meeting.idle.append(stream)

    def _stream_closed(self, meeting_id: MeetingId, stream: TtsStream) -> None:
        meeting = self._meetings.get(meeting_id)
        if meeting is not None and stream in meeting.idle:
            meeting.idle.remove(stream)
            self._refill_soon(meeting_id)

    async def _open(self, meeting_id: MeetingId, voice: Voice) -> TtsStream:
        async def connect_once() -> tuple[ClientConnection, Voice]:
            nonlocal voice
            try:
                return await self._connect(voice), voice
            except SarvamTtsVoiceError as e:
                voice = self._fall_back(voice, e)
                await self._pace.wait()
                return await self._connect(voice), voice

        timing = self._timing
        ws, spoken_in = await connect_with_retries(
            connect_once,
            pace=self._pace,
            attempts=timing.max_open_attempts,
            backoff_s=timing.retry_backoff_s,
            what="TTS stream",
            exhausted=SarvamTtsUnavailableError,
        )
        return TtsStream(ws, spoken_in, timing, lambda s: self._stream_closed(meeting_id, s))

    def _fall_back(self, voice: Voice, refused: SarvamTtsVoiceError) -> Voice:
        """The default voice in place of a refused one, for every meeting speaking it; raises
        `refused` if it was the default."""
        fallback = self._voices.refuse(voice, str(refused))
        if fallback is None:
            raise refused
        for meeting in self._meetings.values():
            if meeting.voice == voice:
                meeting.voice = fallback
        return fallback

    async def _connect(self, voice: Voice) -> ClientConnection:
        ws = await open_websocket(
            self._cloned_url if voice.cloned else self._url,
            self._api_key,
            refused=_from_http_status,
            open_timeout_s=self._timing.open_timeout_s,
            close_timeout_s=_CLOSE_TIMEOUT_S,
        )
        try:
            await ws.send(json.dumps(_config(voice)))
            await _settle(ws)
        except ConnectionClosed as e:
            await ws.close()
            raise RetryableError(f"closed right after opening: {e!r}") from e
        except BaseException:
            await ws.close()
            raise
        return ws


def _config(voice: Voice) -> dict[str, Any]:
    speaking: dict[str, Any] = (
        {
            "voice_id": voice.speaker,
            "target_language_code": voice.language_code,
            "enable_pretts": True,
        }
        if voice.cloned
        else {
            "speaker": voice.speaker,
            "language_code": voice.language_code,
            "temperature": _TEMPERATURE,
            "enable_preprocessing": True,
        }
    )
    audio = {
        "pace": _PACE,
        "speech_sample_rate": SAMPLE_RATE,
        "output_audio_codec": "linear16",
    }
    return {"type": "config", "data": speaking | audio}


async def _settle(ws: ClientConnection) -> None:
    """Wait briefly for an early rejection of the new stream; silence means it was accepted."""
    try:
        async with asyncio.timeout(_OPEN_SETTLE_S):
            while True:
                message = _parse(await ws.recv())
                if isinstance(message, _Error):
                    raise _from_error(message.data)
                if message is not None:
                    log.warning("Ignored an unexpected Sarvam TTS message before any text")
    except TimeoutError:
        return
    except ConnectionClosed as e:
        code = e.rcvd.code if e.rcvd else None
        if code in _RETRYABLE_CLOSES:
            raise RetryableError(f"close {code}") from e
        raise SarvamTtsError(f"Sarvam closed the TTS stream on open (code {code})") from e


def _from_http_status(status: int) -> Exception:
    if status == _OUT_OF_CREDITS:
        log.error("Sarvam is OUT OF CREDITS (402): the Agent cannot speak until it is topped up")
        return SarvamTtsCreditsError("Sarvam is out of credits (HTTP 402)")
    return refusal(status, what="TTS stream", auth=SarvamTtsAuthError, other=SarvamTtsError)
