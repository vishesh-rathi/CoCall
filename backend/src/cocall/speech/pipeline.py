"""AudioChunks for one meeting in, Utterances out: one speaker per participant, one shared pool."""

import asyncio
import logging
from collections.abc import AsyncIterable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

from cocall.config import Settings
from cocall.speech.detection import (
    SpeechAudio,
    SpeechDetector,
    SpeechEnded,
    SpeechEvent,
    SpeechStarted,
)
from cocall.speech.model import SAMPLE_RATE_HZ, AudioChunk
from cocall.speech.sarvam import (
    Final,
    PoolTiming,
    SarvamPool,
    SarvamStream,
    SarvamStreamClosedError,
    SarvamUnavailableError,
)
from cocall.transcript.model import MeetingId, Participant, Utterance, UtteranceSink

log = logging.getLogger(__name__)

_SYNC_ATTEMPTS = 2


@dataclass(frozen=True, slots=True)
class StreamTiming:
    open_spacing_s: float = 0.3
    """Sarvam rejects connections opened in a burst (close 1003) well below the concurrency cap."""
    retry_backoff_s: float = 0.5
    max_open_attempts: int = 5
    keepalive_s: float = 20.0
    """Sarvam closes a stream after 60 s without audio (1008) unless it is pinged."""
    warm_ttl_s: float = 90.0
    """How long a participant's stream stays open, pinged, after they last spoke."""
    audio_gap_s: float = 1.0
    """Wall-clock gap in a speaker's audio (muted, dropped) that ends their Utterance."""


@dataclass(frozen=True, slots=True)
class MeetingSpeechReport:
    meeting_length: timedelta
    billed_audio: timedelta
    """Sum of Sarvam's `session.end.audio_duration_s` over every stream opened for the meeting."""
    streams_opened: int

    def __add__(self, other: "MeetingSpeechReport") -> "MeetingSpeechReport":
        """Both parts of a meeting, such as before and after an ingest reconnection."""
        return MeetingSpeechReport(
            meeting_length=self.meeting_length + other.meeting_length,
            billed_audio=self.billed_audio + other.billed_audio,
            streams_opened=self.streams_opened + other.streams_opened,
        )


class SpeechPipeline:
    """Transcribes meetings through Sarvam. Create one per process: the pool is account-wide."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        max_streams: int,
        timing: StreamTiming | None = None,
    ) -> None:
        self._timing = timing or StreamTiming()
        self._pool = SarvamPool(
            url,
            api_key,
            max_streams,
            PoolTiming(
                self._timing.open_spacing_s,
                self._timing.retry_backoff_s,
                self._timing.max_open_attempts,
            ),
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "SpeechPipeline":
        return cls(
            url=settings.sarvam_stt_ws_url,
            api_key=settings.sarvam_api_key.get_secret_value(),
            max_streams=settings.sarvam_max_concurrent_streams,
        )

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        keyterms: Sequence[str] = (),
    ) -> MeetingSpeechReport:
        """Consume the meeting's audio until it ends, delivering each Utterance to `sink`."""
        utterances: asyncio.Queue[Utterance | None] = asyncio.Queue()
        speakers: dict[str, _Speaker] = {}
        clock = _MeetingClock()
        async with asyncio.TaskGroup() as delivery:
            delivery.create_task(_deliver(utterances, sink))
            async with asyncio.TaskGroup() as speaking:
                async for chunk in chunks:
                    clock.observe(chunk)
                    key = chunk.participant.key
                    if key not in speakers:
                        speakers[key] = _Speaker(
                            meeting_id,
                            chunk.participant,
                            self._pool,
                            self._timing,
                            keyterms,
                            utterances,
                        )
                        speaking.create_task(speakers[key].run())
                    speakers[key].push(chunk)
                for speaker in speakers.values():
                    speaker.finish()
            utterances.put_nowait(None)
        report = MeetingSpeechReport(
            meeting_length=clock.length,
            billed_audio=sum((s.billed_audio for s in speakers.values()), timedelta()),
            streams_opened=sum(s.streams_opened for s in speakers.values()),
        )
        log.info(
            "Meeting %s: Sarvam billed %.1f s of audio for a %.1f s meeting (%d streams)",
            meeting_id,
            report.billed_audio.total_seconds(),
            report.meeting_length.total_seconds(),
            report.streams_opened,
        )
        return report


async def _deliver(utterances: asyncio.Queue[Utterance | None], sink: UtteranceSink) -> None:
    while (utterance := await utterances.get()) is not None:
        await sink.accept(utterance)


@dataclass
class _MeetingClock:
    first: datetime | None = None
    last: datetime | None = None

    def observe(self, chunk: AudioChunk) -> None:
        end = chunk.captured_at + timedelta(seconds=len(chunk.pcm) / (SAMPLE_RATE_HZ * 2))
        self.first = self.first or chunk.captured_at
        self.last = max(self.last or end, end)

    @property
    def length(self) -> timedelta:
        if self.first is None or self.last is None:
            return timedelta()
        return self.last - self.first


@dataclass
class _Utterance:
    started_at: datetime
    audio: list[bytes]
    stream: SarvamStream | None = None
    serial: int = -1
    idx: int = -1
    sent: int = 0
    dropped: bool = False


@dataclass
class _Speaker:
    """One participant: speech detection, their Sarvam stream, and Utterance assembly."""

    meeting_id: MeetingId
    participant: Participant
    pool: SarvamPool
    timing: StreamTiming
    keyterms: Sequence[str]
    utterances: asyncio.Queue[Utterance | None]
    _chunks: asyncio.Queue[AudioChunk | None] = field(
        default_factory=asyncio.Queue[AudioChunk | None]
    )
    _detector: SpeechDetector = field(default_factory=SpeechDetector)
    _stream: SarvamStream | None = None
    _streams: list[SarvamStream] = field(default_factory=list[SarvamStream])
    _current: _Utterance | None = None
    _spans: dict[tuple[int, int], tuple[datetime, datetime]] = field(
        default_factory=dict[tuple[int, int], tuple[datetime, datetime]]
    )
    _last_spoke_at: float = 0.0

    @property
    def streams_opened(self) -> int:
        return len(self._streams)

    @property
    def billed_audio(self) -> timedelta:
        return timedelta(seconds=sum(s.audio_duration_s or 0.0 for s in self._streams))

    def push(self, chunk: AudioChunk) -> None:
        self._chunks.put_nowait(chunk)

    def finish(self) -> None:
        self._chunks.put_nowait(None)

    async def run(self) -> None:
        while True:
            try:
                chunk = await asyncio.wait_for(self._chunks.get(), self._idle_timeout())
            except TimeoutError:
                await self._handle(self._detector.cut())
                await self._maintain_stream()
                continue
            if chunk is None:
                break
            self.participant = chunk.participant
            await self._handle(self._detector.feed(chunk))
            await self._maintain_stream()
        await self._handle(self._detector.cut())
        await self._close_stream()

    def _idle_timeout(self) -> float | None:
        if self._detector.speaking:
            return self.timing.audio_gap_s
        if self._stream is None:
            return None
        return self.timing.keepalive_s

    async def _handle(self, events: Iterable[SpeechEvent]) -> None:
        for event in events:
            match event:
                case SpeechStarted(at, pre_roll):
                    self._current = _Utterance(at, [pre_roll])
                    await self._sync()
                case SpeechAudio(pcm):
                    assert self._current is not None
                    self._current.audio.append(pcm)
                    await self._sync()
                case SpeechEnded(at):
                    await self._sync(ended_at=at)
                    self._current = None
                    self._last_spoke_at = _now()

    async def _sync(self, ended_at: datetime | None = None) -> None:
        """Bring Sarvam up to date with the current Utterance, reopening if the stream dropped."""
        utterance = self._current
        if utterance is None or utterance.dropped:
            return
        for _ in range(_SYNC_ATTEMPTS):
            try:
                await self._push(utterance, ended_at)
                return
            except SarvamStreamClosedError:
                log.warning(
                    "Sarvam stream for %s dropped mid-Utterance; reopening", self.participant.name
                )
            except SarvamUnavailableError as e:
                log.error("Dropping an Utterance by %s: %s", self.participant.name, e)
                break
        utterance.dropped = True

    async def _push(self, utterance: _Utterance, ended_at: datetime | None) -> None:
        stream = await self._live_stream()
        if utterance.stream is not stream:
            utterance.stream, utterance.serial = stream, len(self._streams) - 1
            utterance.idx, utterance.sent = await stream.start_utterance(), 0
        while utterance.sent < len(utterance.audio):
            await stream.send_audio(utterance.audio[utterance.sent])
            utterance.sent += 1
        if ended_at is not None:
            self._spans[(utterance.serial, utterance.idx)] = (utterance.started_at, ended_at)
            await stream.end_utterance()

    async def _live_stream(self) -> SarvamStream:
        if self._stream is not None and not self._stream.closed:
            return self._stream
        serial = len(self._streams)
        self._stream = await self.pool.open(partial(self._on_final, serial), self.keyterms)
        self._streams.append(self._stream)
        self._last_spoke_at = _now()
        return self._stream

    async def _on_final(self, serial: int, final: Final) -> None:
        span = self._spans.pop((serial, final.utterance_idx), None)
        if span is None:
            log.warning("Sarvam final for an unknown Utterance by %s", self.participant.name)
            return
        if not final.text.strip():
            return
        started_at, ended_at = span
        self.utterances.put_nowait(
            Utterance(
                self.meeting_id, self.participant, started_at, ended_at, final.text, final.language
            )
        )

    async def _maintain_stream(self) -> None:
        stream = self._stream
        if stream is None or self._current is not None:
            return
        if stream.closed:
            self._stream = None
        elif _now() - self._last_spoke_at >= self.timing.warm_ttl_s:
            await self._close_stream()
        else:
            try:
                await stream.keep_alive_if_due(self.timing.keepalive_s)
            except SarvamStreamClosedError:
                self._stream = None

    async def _close_stream(self) -> None:
        if self._stream is not None:
            await self._stream.end()
            self._stream = None


def _now() -> float:
    return asyncio.get_running_loop().time()
