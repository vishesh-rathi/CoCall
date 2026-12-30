"""Reading Recall's built-in real-time transcription (`transcript.data`) as Utterances."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.core.logs import shape_of
from app.recall.errors import RecallPayloadError
from app.recall.realtime import RealtimeEvent, RecallParticipant, RecallTimestamp
from app.transcript.model import MeetingId, Utterance, language_tag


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


class _RecordingTimestamp(RecallTimestamp):
    relative: float


class _SpeechOnData(BaseModel):
    timestamp: _RecordingTimestamp


class _TranscriptEvent(RealtimeEvent[Literal["transcript.data"], _TranscriptData]):
    pass


class _SpeechOnEvent(RealtimeEvent[Literal["participant_events.speech_on"], _SpeechOnData]):
    pass


_Event = TypeAdapter[_TranscriptEvent | _SpeechOnEvent](
    Annotated[_TranscriptEvent | _SpeechOnEvent, Field(discriminator="event")]
)


TRANSCRIPT_EVENT = "transcript.data"
# Speech events carry absolute timestamps, which transcript words lack (see the reader).
SPEECH_ON_EVENT = "participant_events.speech_on"


@dataclass(frozen=True, slots=True)
class RecallTranscription:
    """Recall's built-in real-time transcription, a debugging fallback (ADR 0005)."""

    provider: str = "soniox_streaming"
    """A Recall streaming provider key, such as `soniox_streaming` or `deepgram_streaming`."""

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


def _utc_now() -> datetime:
    return datetime.now(UTC)


class RecallTranscriptReader:
    """Turns one meeting's realtime transcription messages into Utterances."""

    def __init__(self, meeting_id: MeetingId, *, clock: Callable[[], datetime] = _utc_now) -> None:
        self._meeting_id = meeting_id
        self._clock = clock
        self._recording_started_at: datetime | None = None

    def read(self, message: str | bytes) -> Utterance | None:
        try:
            event = _Event.validate_json(message)
        except ValidationError as error:
            raise RecallPayloadError(
                f"Unrecognised Recall transcript event: {shape_of(error)}"
            ) from None

        if isinstance(event, _SpeechOnEvent):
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
            language=language_tag(transcript.language_code),
        )
