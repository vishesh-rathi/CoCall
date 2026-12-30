"""The pipeline transcribes through any `Recognition`: here one in memory, no vendor's."""

from collections.abc import Callable, Sequence
from uuid import uuid4

import pytest

from app.speech import SpeechPipeline
from app.speech.recognition import Final, FinalHandler, RecognitionRefusedError
from app.transcript.model import Participant
from tests.fakes.utterance_sink import ListSink
from tests.speech.audio import chunks_for, silence, speech, stream

ASHA = Participant(key="100", name="Asha")


class InMemoryStream:
    audio_duration_s: float | None = None

    def __init__(self, on_final: FinalHandler) -> None:
        self._on_final = on_final
        self._pieces = 0
        self.closed = False

    async def start_utterance(self) -> int:
        self._pieces += 1
        return self._pieces - 1

    async def send_audio(self, pcm: bytes) -> None:
        pass

    async def end_utterance(self) -> None:
        await self._on_final(Final(self._pieces - 1, "Thirty lakh a year.", "en-IN"))

    async def keep_alive_if_due(self, interval_s: float) -> None:
        pass

    async def end(self) -> None:
        self.closed, self.audio_duration_s = True, 1.5

    def abort(self) -> None:
        self.closed = True


class InMemoryRecognition:
    contended = False

    def __init__(self, *, refuses: bool = False) -> None:
        self._refuses = refuses

    async def open(
        self,
        on_final: FinalHandler,
        keyterms: Sequence[str] = (),
        on_closed: Callable[[], None] = lambda: None,
    ) -> InMemoryStream:
        if self._refuses:
            raise RecognitionRefusedError("bad key")
        return InMemoryStream(on_final)

    async def hear(self, pcm: bytes, language: str, keyterms: Sequence[str] = ()) -> str:
        return ""


async def test_speech_is_transcribed_by_whichever_recogniser_it_is_given() -> None:
    sink = ListSink()
    audio = chunks_for(ASHA, silence(0.5), speech(1.5, seed=7), silence(2.5))

    report = await SpeechPipeline(InMemoryRecognition()).transcribe(uuid4(), stream(audio), sink)

    [utterance] = sink.utterances
    assert (utterance.participant, utterance.text) == (ASHA, "Thirty lakh a year.")
    assert report.billed_audio.total_seconds() == 1.5


async def test_refused_credentials_end_the_transcription() -> None:
    audio = chunks_for(ASHA, silence(0.5), speech(1.5, seed=7), silence(2.5))

    with pytest.RaisesGroup(RecognitionRefusedError, flatten_subgroups=True):
        await SpeechPipeline(InMemoryRecognition(refuses=True)).transcribe(
            uuid4(), stream(audio), ListSink()
        )
