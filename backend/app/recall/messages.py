"""Reading what Recall streams to the ingest websocket, as `bridge.BridgeMessages`."""

from datetime import timedelta

from app.bridge import ChatMessage
from app.recall.audio import parse_audio_packet
from app.recall.chat import parse_chat_message
from app.recall.transcript import RecallTranscription, RecallTranscriptReader
from app.speech.model import AudioChunk
from app.transcript.model import MeetingId


class RecallMessages:
    def __init__(self, transcription: RecallTranscription | None = None) -> None:
        """`transcription` as the bot was sent with it (`RecallClient`)."""
        self._transcription = transcription

    @property
    def transcribes(self) -> bool:
        return self._transcription is not None

    @property
    def reconnects_within(self) -> timedelta:
        """Recall tries a lost connection again 30 times, 3 s apart, then never again for that
        bot."""
        return timedelta(seconds=100)

    def audio(self, message: str | bytes) -> AudioChunk:
        return parse_audio_packet(message)

    def chat(self, message: str | bytes) -> ChatMessage:
        return parse_chat_message(message)

    def transcript_reader(self, meeting_id: MeetingId) -> RecallTranscriptReader:
        return RecallTranscriptReader(meeting_id)
