"""What the pipeline needs of a realtime speech-to-text service; `sarvam.stt` provides it.

A service transcribes the pieces of speech it is handed (`start_utterance` to `end_utterance`) and
gives each one's text as a `Final`: where Utterances begin and end is the pipeline's to say."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol


class RecognitionError(Exception):
    """The service failed, for this piece of speech or for now."""


class RecognitionRefusedError(RecognitionError):
    """The service refuses our credentials, so nothing can be transcribed."""


class RecognitionStreamClosedError(RecognitionError):
    """The stream closed while it was in use; another may be opened."""


@dataclass(frozen=True, slots=True)
class Final:
    utterance_idx: int
    text: str
    language: str | None
    guessed: bool = False
    """The recogniser couldn't tell the language, and fell back on one."""


type FinalHandler = Callable[[Final], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class StreamTiming:
    """How streams are opened, kept and given up."""

    open_spacing_s: float = 0.3
    """Streams are opened this far apart: services reject a burst well below their cap."""
    retry_backoff_s: float = 0.5
    max_open_attempts: int = 5
    keepalive_s: float = 20.0
    """Services close a stream left without audio (Sarvam after 60 s) unless it is pinged."""
    warm_ttl_s: float = 90.0
    """How long a participant's stream stays open, pinged, after they last spoke."""
    contended_idle_s: float = 5.0
    """While others wait for a stream, an idle participant gives theirs up after this."""
    slot_wait_s: float = 60.0
    """How long a participant waits for a free stream before that piece of speech is dropped."""
    reply_timeout_s: float = 10.0
    """How long the service may take to begin a session, or to finish one after `end`."""
    final_timeout_s: float = 20.0
    """How long a piece of speech may wait for its text before it is given up."""


DEFAULT_STREAM_TIMING = StreamTiming()


class RecognitionStream(Protocol):
    """One participant's open stream. Sending on one that has closed raises
    RecognitionStreamClosedError."""

    @property
    def closed(self) -> bool: ...

    @property
    def audio_duration_s(self) -> float | None:
        """The audio billed, once the service has said."""
        ...

    async def start_utterance(self) -> int:
        """Begin a piece; its index is the one its `Final` carries."""
        ...

    async def send_audio(self, pcm: bytes) -> None:
        """`speech.model`'s PCM, in any length."""
        ...

    async def end_utterance(self) -> None: ...

    async def keep_alive_if_due(self, interval_s: float) -> None: ...

    async def end(self) -> None:
        """Finish gracefully: every pending `Final` comes first."""
        ...

    def abort(self) -> None:
        """Drop the stream now."""
        ...


class Recognition(Protocol):
    """The service, shared by the whole process: its limit on streams is the account's."""

    @property
    def contended(self) -> bool:
        """Someone is waiting for a stream: idle participants should give theirs up."""
        ...

    async def open(
        self,
        on_final: FinalHandler,
        keyterms: Sequence[str] = (),
        on_closed: Callable[[], None] = ...,
    ) -> RecognitionStream:
        """`keyterms` bias it toward the meeting's names and jargon. `on_closed` runs once the
        stream has closed, after its last final. Raises RecognitionError if none can be opened."""
        ...

    async def hear(self, pcm: bytes, language: str, keyterms: Sequence[str] = ()) -> str:
        """The text of one piece of speech known to be in `language` (`gu-IN`). Raises
        RecognitionError, at once if every stream is taken: live speech goes first."""
        ...
