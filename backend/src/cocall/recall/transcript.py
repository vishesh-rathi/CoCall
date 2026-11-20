"""Reading Recall's built-in real-time transcription (`transcript.data`) as Utterances."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from cocall.config import Settings
from cocall.recall.errors import RecallPayloadError
from cocall.recall.participant import RecallParticipant
from cocall.transcript.model import MeetingId, Utterance


class _Relative(BaseModel):
    relative: float


class _Word(BaseModel):
    text: str
    start_timestamp: _Relative
    end_timestamp: _Relative | None


class _TranscriptData(BaseModel):
    words: list[_Word]
    language_code: str | None = None
    participant: RecallParticipant


class _TranscriptEnvelope(BaseModel):
    data: _TranscriptData


class _TranscriptEvent(BaseModel):
    event: Literal["transcript.data"]
    data: _TranscriptEnvelope


class _Timestamp(BaseModel):
    absolute: datetime
    relative: float


class _ParticipantEventData(BaseModel):
    timestamp: _Timestamp


class _ParticipantEventEnvelope(BaseModel):
    data: _ParticipantEventData


class _ParticipantEvent(BaseModel):
    event: Literal["participant_events.speech_on"]
    data: _ParticipantEventEnvelope


_Event = TypeAdapter[_TranscriptEvent | _ParticipantEvent](
    Annotated[_TranscriptEvent | _ParticipantEvent, Field(discriminator="event")]
)


TRANSCRIPT_EVENT = "transcript.data"
# Speech events carry absolute timestamps, which transcript words lack (see the reader).
SPEECH_ON_EVENT = "participant_events.speech_on"


@dataclass(frozen=True, slots=True)
class RecallTranscription:
    """Recall's built-in real-time transcription, the debugging fallback to Sarvam (ADR 0005)."""

    provider: str
    """A Recall streaming provider key, such as `soniox_streaming` or `deepgram_streaming`."""

    @classmethod
    def from_settings(cls, settings: Settings) -> "RecallTranscription | None":
        """None when the meeting is transcribed by our own Sarvam pipeline, the default."""
        if settings.transcription_source == "sarvam":
            return None
        return cls(provider=settings.recall_transcription_provider)

    def recording_config(self) -> dict[str, Any]:
        return {
            "transcript": {
                "provider": {self.provider: {}},
                "diarization": {"use_separate_streams_when_available": True},
            }
        }

    @property
    def realtime_events(self) -> list[str]:
        return [TRANSCRIPT_EVENT, SPEECH_ON_EVENT]


type Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class RecallTranscriptReader:
    """Turns one meeting's realtime transcription messages into Utterances."""

    def __init__(self, meeting_id: MeetingId, *, clock: Clock = _utc_now) -> None:
        self._meeting_id = meeting_id
        self._clock = clock
        self._recording_started_at: datetime | None = None

    def read(self, message: str | bytes) -> Utterance | None:
        try:
            event = _Event.validate_json(message)
        except ValidationError as error:
            raise RecallPayloadError(f"Unrecognised Recall transcript event: {error}") from error

        if isinstance(event, _ParticipantEvent):
            timestamp = event.data.data.timestamp
            self._recording_started_at = timestamp.absolute - timedelta(seconds=timestamp.relative)
            return None
        return self._utterance(event.data.data)

    def _utterance(self, transcript: _TranscriptData) -> Utterance | None:
        if not transcript.words:
            return None
        first, last = transcript.words[0], transcript.words[-1]
        start = timedelta(seconds=first.start_timestamp.relative)
        end = timedelta(seconds=(last.end_timestamp or last.start_timestamp).relative)
        # Transcript words carry only relative times; an estimate keeps Utterances flowing
        # until a participant event gives the exact recording start.
        if self._recording_started_at is None:
            self._recording_started_at = self._clock() - end
        recording_started_at = self._recording_started_at
        return Utterance(
            meeting_id=self._meeting_id,
            participant=transcript.participant.to_participant(),
            started_at=recording_started_at + start,
            ended_at=recording_started_at + end,
            text=" ".join(word.text for word in transcript.words),
            language=transcript.language_code,
        )
