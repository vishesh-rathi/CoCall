"""`ingest.Speech`, standing in for the Sarvam speech pipeline."""

from collections.abc import AsyncIterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from app.speech import Keyterms, MeetingSpeechReport
from app.speech.model import AudioChunk
from app.transcript.model import MeetingId, Utterance, UtteranceSink


def echoed(meeting_id: MeetingId, chunk: AudioChunk, language: str = "en-IN") -> Utterance:
    """The chunk's PCM, read as text, as one Utterance at the chunk's time."""
    at = chunk.captured_at
    return Utterance(meeting_id, chunk.participant, at, at, chunk.pcm.decode(), language)


@dataclass
class EchoSpeech:
    """Each chunk is one Utterance (`echoed`), billed as a second of audio over one stream per
    connection; records the keyterms it was given."""

    language: str = "en-IN"
    keyterms: list[Sequence[str]] = field(default_factory=list[Sequence[str]])

    async def transcribe(
        self,
        meeting_id: MeetingId,
        chunks: AsyncIterable[AudioChunk],
        sink: UtteranceSink,
        *,
        keyterms: Keyterms,
    ) -> MeetingSpeechReport:
        self.keyterms.append(await keyterms())
        heard = 0
        async for chunk in chunks:
            heard += 1
            await sink.accept(echoed(meeting_id, chunk, self.language))
        seconds = timedelta(seconds=heard)
        return MeetingSpeechReport(meeting_length=seconds, billed_audio=seconds, streams_opened=1)
