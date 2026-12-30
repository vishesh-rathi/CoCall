"""Speech Saaras takes for English because it can't tell its language."""

from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import uuid4

import pytest

from app.sarvam.stt import SarvamPool
from app.speech import SpeechPipeline, StreamTiming
from app.speech.recognition import RecognitionError
from app.speech.rehearing import LanguageOf
from app.transcript.model import Participant
from tests.fakes.utterance_sink import ListSink
from tests.speech.audio import chunks_for, silence, speech, stream
from tests.speech.fake_sarvam import (
    API_KEY,
    BYTES_PER_SECOND,
    FakeSarvam,
    running_fake_sarvam,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")

ASHA = Participant(key="100", name="Asha")
FAST = replace(StreamTiming(), open_spacing_s=0.05, retry_backoff_s=0.05)
GUESSED = "CoCall to Gujaratima vaat kari shake che."
SAID = "CoCall, તું ગુજરાતીમાં વાત કરી શકે છે?"


@pytest.fixture
async def sarvam() -> AsyncIterator[FakeSarvam]:
    async with running_fake_sarvam() as fake:
        yield fake


class Languages:
    """Names every text's language as `language`, or fails; remembers what it was asked."""

    def __init__(self, language: str | None = None) -> None:
        self.language = language
        self.failing = False
        self.asked: list[str] = []

    async def of(self, text: str) -> str | None:
        self.asked.append(text)
        if self.failing:
            raise RecognitionError("down")
        return self.language


async def transcribed(
    sarvam: FakeSarvam, clip: bytes, language_of: LanguageOf | None, *, max_streams: int = 20
) -> ListSink:
    sink = ListSink()
    pipeline = SpeechPipeline(
        SarvamPool(sarvam.url, API_KEY, max_streams, FAST), timing=FAST, language_of=language_of
    )
    audio = chunks_for(ASHA, silence(0.5), clip, silence(2.5))
    await pipeline.transcribe(uuid4(), stream(audio), sink)
    return sink


async def test_gujarati_taken_for_english_is_heard_again_as_gujarati(sarvam: FakeSarvam) -> None:
    clip = speech(1.5, seed=201)
    sarvam.script_unrecognised(clip, SAID, "gu-IN", guessed=GUESSED)
    languages = Languages("gu-IN")

    sink = await transcribed(sarvam, clip, languages.of)

    [utterance] = sink.utterances
    assert (utterance.text, utterance.language) == (SAID, "gu-IN")
    assert languages.asked == [GUESSED]
    [_first, again] = sarvam.accepted
    assert again.query["language_code"] == "gu-IN"
    assert clip in again.audio


async def test_english_saaras_was_unsure_of_stands_as_heard(sarvam: FakeSarvam) -> None:
    clip = speech(1.5, seed=202)
    sarvam.script_unrecognised(clip, "unused", "gu-IN", guessed="Yes, that works.")

    sink = await transcribed(sarvam, clip, Languages("en-IN").of)

    assert [u.text for u in sink.utterances] == ["Yes, that works."]
    assert len(sarvam.accepted) == 1


async def test_speech_saaras_is_sure_of_is_not_asked_about(sarvam: FakeSarvam) -> None:
    clip = speech(1.5, seed=203)
    sarvam.script(clip, "Let us talk about pricing", "en-IN")
    languages = Languages("gu-IN")

    sink = await transcribed(sarvam, clip, languages.of)

    assert [u.text for u in sink.utterances] == ["Let us talk about pricing"]
    assert languages.asked == []


async def test_a_word_or_two_is_not_held_back_to_be_heard_again(sarvam: FakeSarvam) -> None:
    clip = speech(1.0, seed=204)
    sarvam.script_unrecognised(clip, "હા જી", "gu-IN", guessed="Ha ji.")
    languages = Languages("gu-IN")

    sink = await transcribed(sarvam, clip, languages.of)

    assert [u.text for u in sink.utterances] == ["Ha ji."]
    assert languages.asked == []


async def test_speech_is_never_lost_when_its_language_cant_be_told(
    sarvam: FakeSarvam, caplog: pytest.LogCaptureFixture
) -> None:
    clip = speech(1.5, seed=205)
    sarvam.script_unrecognised(clip, SAID, "gu-IN", guessed=GUESSED)
    languages = Languages()
    languages.failing = True

    sink = await transcribed(sarvam, clip, languages.of)

    assert [u.text for u in sink.utterances] == [GUESSED]
    assert "Couldn't hear speech again" in caplog.text
    assert GUESSED not in caplog.text


async def test_with_no_stream_free_the_words_stand_in_the_language_found(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.5, seed=206)
    sarvam.script_unrecognised(clip, SAID, "gu-IN", guessed=GUESSED)

    sink = await transcribed(sarvam, clip, Languages("gu-IN").of, max_streams=1)

    assert [(u.text, u.language) for u in sink.utterances] == [(GUESSED, "gu-IN")]


async def test_speech_heard_again_is_billed_even_if_it_reads_the_same(sarvam: FakeSarvam) -> None:
    clip = speech(1.5, seed=207)
    sarvam.script_unrecognised(clip, SAID, "gu-IN", guessed=GUESSED)
    pool = SarvamPool(sarvam.url, API_KEY, 20, FAST)
    pipeline = SpeechPipeline(pool, timing=FAST, language_of=Languages("hi-IN").of)
    audio = chunks_for(ASHA, silence(0.5), clip, silence(2.5))

    report = await pipeline.transcribe(uuid4(), stream(audio), ListSink())

    assert len(sarvam.accepted) == 2
    sent = sum(len(c.audio) for c in sarvam.accepted) / BYTES_PER_SECOND
    assert report.billed_audio.total_seconds() == pytest.approx(sent)
