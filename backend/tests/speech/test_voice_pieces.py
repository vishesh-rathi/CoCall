"""The pipeline in a meeting with voice on: early text for the listener, same Transcript."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from app.core.lifetimes import MeetingLifetimes
from app.core.rate_limit import RateLimiter
from app.sarvam.stt import SarvamPool
from app.speech import (
    SpeakingPaused,
    SpeechHeard,
    SpeechListener,
    SpeechPipeline,
    StreamTiming,
    VoicedFor,
    VoiceSignal,
)
from app.speech.detection import DetectionTiming, SpeechDetector, SpeechEvent
from app.speech.model import AudioChunk
from app.speech.rehearing import LanguageOf
from app.transcript.model import MeetingId, Participant
from app.voice import VoiceInvocation, VoiceListening
from app.voice.interruptions import DEFAULT_INTERRUPTION_TIMING, Interruption, Phase
from tests.fakes.utterance_sink import ListSink
from tests.speech.audio import (
    CHUNK_MS,
    MEETING_START,
    Pause,
    chunks_for,
    silence,
    speech,
    stream,
)
from tests.speech.fake_sarvam import API_KEY, BYTES_PER_SECOND, FakeSarvam, running_fake_sarvam
from tests.waiting import until

pytestmark = pytest.mark.asyncio(loop_scope="session")

ASHA = Participant(key="100", name="Asha")
MEETING = uuid4()
FAST = replace(StreamTiming(), open_spacing_s=0.05, retry_backoff_s=0.05)
QUESTION_END_S = DetectionTiming().question_pause.total_seconds()


class Recording:
    """A SpeechListener that keeps what it heard: runs of voice apart from the rest."""

    def __init__(self, *, fails: bool = False) -> None:
        self.signals: list[VoiceSignal] = []
        self.runs: list[VoicedFor] = []
        self.heard_in_order: list[VoiceSignal] = []
        self.stopped = False
        self.fails = fails
        self.lost_track_of: list[Participant] = []

    def hear(self, signal: VoiceSignal) -> None:
        self.heard_in_order.append(signal)
        if isinstance(signal, VoicedFor):
            self.runs.append(signal)
        else:
            self.signals.append(signal)
        if self.fails:
            raise RuntimeError("listener exploded")

    def lost(self, participant: Participant) -> None:
        self.lost_track_of.append(participant)

    def stop(self) -> None:
        self.stopped = True


def listening_with(listener: SpeechListener | None):
    async def listen(_meeting_id: MeetingId) -> SpeechListener | None:
        return listener

    return listen


@pytest.fixture
async def sarvam() -> AsyncIterator[FakeSarvam]:
    async with running_fake_sarvam() as fake:
        yield fake


def pipeline(
    sarvam: FakeSarvam,
    listener: SpeechListener | None = None,
    language_of: LanguageOf | None = None,
) -> SpeechPipeline:
    return SpeechPipeline(
        SarvamPool(sarvam.url, API_KEY, 20, FAST),
        timing=FAST,
        listen=listening_with(listener),
        language_of=language_of,
    )


async def test_a_question_heard_again_in_its_language_reaches_the_listener_before_its_pause(
    sarvam: FakeSarvam,
) -> None:
    said = "CoCall, તું ગુજરાતીમાં વાત કરી શકે છે?"
    clip = speech(1.5, seed=301)
    sarvam.script_unrecognised(
        clip, said, "gu-IN", guessed="CoCall to Gujaratima vaat kari shake che."
    )

    async def gujarati(_text: str) -> str:
        await asyncio.sleep(0.1)
        return "gu-IN"

    ears, sink = Recording(), ListSink()
    audio = chunks_for(ASHA, clip, silence(2.5))
    await pipeline(sarvam, ears, gujarati).transcribe(MEETING, stream(audio), sink)

    [heard] = [s for s in ears.signals if isinstance(s, SpeechHeard)]
    assert (heard.text, heard.language) == (said, "gu-IN")
    after = ears.signals[ears.signals.index(heard) + 1 :]
    assert any(isinstance(signal, SpeakingPaused) for signal in after)
    assert not any(
        isinstance(signal, SpeakingPaused) for signal in ears.signals[: ears.signals.index(heard)]
    )
    assert [u.text for u in sink.utterances] == [said]


async def test_with_voice_on_each_piece_is_heard_in_order_with_its_pauses(
    sarvam: FakeSarvam,
) -> None:
    wake, question = speech(0.8, seed=60), speech(1.2, seed=61)
    sarvam.script(wake, "Hey CoCall")
    sarvam.script(question, "pricing kya bola tha?")
    listener = Recording()

    audio = chunks_for(ASHA, wake, silence(1.0), question, silence(2.5))
    await pipeline(sarvam, listener).transcribe(MEETING, stream(audio), ListSink())

    kinds = [type(s).__name__ for s in listener.signals]
    assert kinds == [
        "SpeakingBegan",
        "SpeechHeard",
        "SpeakingPaused",
        "SpeakingBegan",
        "SpeechHeard",
        "SpeakingPaused",
    ]
    first, second = [s for s in listener.signals if isinstance(s, SpeechHeard)]
    assert (first.text, first.language, first.opens_utterance) == ("Hey CoCall", "hi-IN", True)
    assert (second.text, second.opens_utterance) == ("pricing kya bola tha?", False)
    assert all(s.meeting_id == MEETING and s.participant == ASHA for s in listener.signals)
    assert listener.stopped


async def test_a_run_of_voice_is_told_at_once_ahead_of_text_still_to_come(
    sarvam: FakeSarvam,
) -> None:
    said = speech(1.2, seed=65)
    sarvam.script(said, "ruko ruko")
    listener = Recording()

    audio = chunks_for(ASHA, said, silence(1.0))
    await pipeline(sarvam, listener).transcribe(MEETING, stream(audio), ListSink())

    marks = DetectionTiming().voiced_marks
    assert [r.voiced >= mark for r, mark in zip(listener.runs, marks, strict=False)] == [True] * 3
    assert listener.runs[0].since == MEETING_START
    assert listener.runs[-1].over
    order = listener.heard_in_order
    first_text = next(i for i, s in enumerate(order) if isinstance(s, SpeechHeard))
    assert isinstance(order[0], VoicedFor)  # before speech is even confirmed
    assert sum(isinstance(s, VoicedFor) for s in order[:first_text]) >= 3


async def test_with_voice_on_utterance_boundaries_are_unchanged_and_cut_speech_is_heard_whole(
    sarvam: FakeSarvam,
) -> None:
    before, after, later = speech(1.5, seed=62), speech(1.0, seed=63), speech(1.0, seed=64)
    # Sarvam closes every utterance it is sent with a full stop, mid-sentence or not.
    sarvam.script(before + silence(0.8) + after, "यह मीटिंग हम को कॉल को टेस्ट करने के लिए रख रहे हैं।")
    sarvam.script(before, "यह मीटिंग हम।")
    sarvam.script(after, "को कॉल को टेस्ट करने के लिए रख रहे हैं।")
    sarvam.script(later, "Baad mein")
    audio = chunks_for(ASHA, before, silence(0.8), after, silence(2.5), later, silence(2.5))

    voice_off, voice_on, listener = ListSink(), ListSink(), Recording()
    off = await pipeline(sarvam).transcribe(MEETING, stream(audio), voice_off)
    on = await pipeline(sarvam, listener).transcribe(MEETING, stream(audio), voice_on)

    def spans(sink: ListSink) -> list[tuple[object, ...]]:
        return [(u.participant, u.started_at, u.ended_at) for u in sink.utterances]

    assert spans(voice_on) == spans(voice_off)
    whole = ["यह मीटिंग हम को कॉल को टेस्ट करने के लिए रख रहे हैं।", "Baad mein"]
    assert [u.text for u in voice_on.utterances] == whole
    assert [u.text for u in voice_off.utterances] == whole
    # The listener still hears each piece as it is said.
    heard = [s.text for s in listener.signals if isinstance(s, SpeechHeard)]
    assert heard[:2] == ["यह मीटिंग हम।", "को कॉल को टेस्ट करने के लिए रख रहे हैं।"]
    # Sarvam is never sent silence alone: no quiet tail, with voice on or off.
    on_stream = sarvam.accepted[-1]
    assert all(any(sent) for c in sarvam.accepted for sent in c.utterances)
    # Two pieces, the cut Utterance again whole (its speech and pauses), then "Baad mein".
    assert on_stream.events.count("speech_start") == 4
    resent = len(on_stream.utterances[2]) / BYTES_PER_SECOND
    assert 1.5 + 0.8 + 1.0 <= resent <= 1.5 + 0.8 + 1.0 + 0.6 + 0.5 + 0.1
    assert on.billed_audio.total_seconds() == pytest.approx(len(on_stream.audio) / BYTES_PER_SECOND)
    assert off.streams_opened == on.streams_opened == 1


async def test_with_voice_on_speech_too_long_to_send_whole_keeps_full_stops_only_at_sentence_pauses(
    sarvam: FakeSarvam,
) -> None:
    # Over the piece limit together, so the pieces' own text is joined.
    first, second, third = speech(7.0, seed=69), speech(6.0, seed=70), speech(4.0, seed=71)
    sarvam.script(first, "Pehle main pricing samjhata hoon.")
    sarvam.script(second, "aur phir rollout.")
    sarvam.script(third, "Bas itna hi.")
    sink = ListSink()

    audio = chunks_for(ASHA, first, silence(0.65), second, silence(1.2), third, silence(2.5))
    await pipeline(sarvam, Recording()).transcribe(MEETING, stream(audio), sink)

    [utterance] = sink.utterances
    assert utterance.text == "Pehle main pricing samjhata hoon aur phir rollout. Bas itna hi."
    [connection] = sarvam.accepted
    assert connection.events.count("speech_start") == 3  # the quiet tail isn't sent


async def test_cut_speech_whose_whole_text_never_comes_falls_back_to_its_pieces_joined(
    sarvam: FakeSarvam,
) -> None:
    before, after = speech(1.5, seed=72), speech(1.0, seed=73)
    sarvam.script(before + silence(0.65) + after, "")
    sarvam.script(before, "यह मीटिंग हम।")
    sarvam.script(after, "रख रहे हैं।")
    sink = ListSink()

    audio = chunks_for(ASHA, before, silence(0.65), after, silence(2.5))
    await pipeline(sarvam, Recording()).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["यह मीटिंग हम रख रहे हैं।"]


async def test_with_voice_off_nothing_is_cut_early(sarvam: FakeSarvam) -> None:
    audio = chunks_for(ASHA, speech(1.0, seed=65), silence(0.8), speech(1.0, seed=66))

    await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink())

    [connection] = sarvam.accepted
    assert connection.events.count("speech_start") == 1


async def test_a_failing_listener_or_voice_lookup_never_touches_the_transcript(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.0, seed=67)
    sarvam.script(clip, "Theek hai")
    audio = chunks_for(ASHA, clip, silence(2.5))

    async def broken(_meeting_id: MeetingId) -> SpeechListener | None:
        raise RuntimeError("database gone")

    failing, unknown = ListSink(), ListSink()
    await pipeline(sarvam, Recording(fails=True)).transcribe(MEETING, stream(audio), failing)
    no_lookup = SpeechPipeline(SarvamPool(sarvam.url, API_KEY, 20, StreamTiming()), listen=broken)
    await no_lookup.transcribe(MEETING, stream(audio), unknown)

    assert [u.text for u in failing.utterances] == ["Theek hai"]
    assert [u.text for u in unknown.utterances] == ["Theek hai"]


async def test_no_audio_arriving_is_a_pause_that_ends_the_question(sarvam: FakeSarvam) -> None:
    # 0.99 s is a whole number of detection frames, so none waits for audio that never comes.
    clip = speech(0.99, seed=68)
    sarvam.script(clip, "CoCall, pricing?")
    listener = Recording()

    audio = [*chunks_for(ASHA, clip), Pause(QUESTION_END_S + 0.3)]
    audio += chunks_for(ASHA, silence(0.1), start=MEETING_START + timedelta(seconds=10))
    await pipeline(sarvam, listener).transcribe(MEETING, stream(audio), ListSink())

    kinds = [type(s).__name__ for s in listener.signals]
    assert kinds[:3] == ["SpeakingBegan", "SpeechHeard", "SpeakingPaused"]


async def paced(
    items: list[AudioChunk | Pause], mark: int, marked_at: list[float]
) -> AsyncIterator[AudioChunk]:
    """Delivers chunks in real time, as the bridge does, noting when item `mark` went out."""
    loop = asyncio.get_running_loop()
    for i, item in enumerate(items):
        if isinstance(item, Pause):
            await asyncio.sleep(item.seconds)
            continue
        yield item
        if i == mark:
            marked_at.append(loop.time())
        await asyncio.sleep(CHUNK_MS / 1000)


async def test_a_spoken_question_is_an_invocation_within_the_question_pause_and_400_ms(
    sarvam: FakeSarvam,
) -> None:
    asked = speech(1.5, seed=69)
    sarvam.script(asked, "CoCall, pricing kya bola tha?")
    invoked: list[tuple[float, VoiceInvocation]] = []
    loop = asyncio.get_running_loop()

    async def voice_on(_meeting_id: MeetingId) -> bool:
        return True

    voice = VoiceListening(
        voice_on=voice_on,
        on_invocation=lambda i: invoked.append((loop.time(), i)),
        per_sender=RateLimiter(3, 60.0),
        lifetimes=MeetingLifetimes(),
    )
    lead_in = chunks_for(ASHA, silence(0.5))
    question = chunks_for(ASHA, asked, start=MEETING_START + timedelta(seconds=0.5))
    tail = chunks_for(ASHA, silence(1.5), start=MEETING_START + timedelta(seconds=2.0))
    audio: list[AudioChunk | Pause] = [*lead_in, *question, *tail]
    question_ended: list[float] = []

    speech_pipeline = SpeechPipeline(
        SarvamPool(sarvam.url, API_KEY, 20, FAST), timing=FAST, listen=voice.listen
    )
    await speech_pipeline.transcribe(
        MEETING, paced(audio, len(lead_in) + len(question) - 1, question_ended), ListSink()
    )

    [(when, invocation)] = invoked
    assert invocation.question == "pricing kya bola tha?"
    assert invocation.participant == ASHA
    assert when - question_ended[0] <= QUESTION_END_S + 0.4


async def test_a_speaker_whose_transcription_fails_lets_go_of_the_floor(
    sarvam: FakeSarvam, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RL-06: Asha's speaker fails mid-speech, before her pause is told; the floor must not stay
    held by her, or every answer would wait for it and go to chat."""
    feed = SpeechDetector.feed

    def fails_once_speaking(detector: SpeechDetector, chunk: AudioChunk) -> Iterator[SpeechEvent]:
        if detector.speaking:
            raise RuntimeError("detector broke")
        return feed(detector, chunk)

    monkeypatch.setattr(SpeechDetector, "feed", fails_once_speaking)

    async def voice_on(_meeting_id: MeetingId) -> bool:
        return True

    voice = VoiceListening(
        voice_on=voice_on,
        on_invocation=lambda _i: None,
        per_sender=RateLimiter(3, 60.0),
        lifetimes=MeetingLifetimes(),
    )
    held_after_failure: list[bool] = []

    async def audio() -> AsyncIterator[AudioChunk]:
        for chunk in chunks_for(ASHA, speech(0.6, seed=70)):
            assert isinstance(chunk, AudioChunk)
            yield chunk
        await asyncio.sleep(0.2)  # well short of the question pause: only the failure frees it
        held_after_failure.append(voice.floor(MEETING).held)

    async def listen(meeting_id: MeetingId) -> SpeechListener | None:
        listener = await voice.listen(meeting_id)
        assert listener is not None
        return Told(listener, told)

    told: list[str] = []
    speech_pipeline = SpeechPipeline(
        SarvamPool(sarvam.url, API_KEY, 20, FAST), timing=FAST, listen=listen
    )
    await speech_pipeline.transcribe(MEETING, audio(), ListSink())

    assert told[:2] == ["SpeakingBegan", "lost Asha"]
    assert held_after_failure == [False]


class Told:
    """A listener passing everything on to `listener`, noting what it was told."""

    def __init__(self, listener: SpeechListener, told: list[str]) -> None:
        self._listener = listener
        self._told = told

    def hear(self, signal: VoiceSignal) -> None:
        if not isinstance(signal, VoicedFor):
            self._told.append(type(signal).__name__)
        self._listener.hear(signal)

    def lost(self, participant: Participant) -> None:
        self._told.append(f"lost {participant.name}")
        self._listener.lost(participant)

    def stop(self) -> None:
        self._listener.stop()


async def test_a_backchannel_said_over_the_agent_lets_it_go_on(sarvam: FakeSarvam) -> None:
    haan = speech(0.45, seed=2)
    sarvam.script(haan[:3200], "haan")
    listener = Recording()

    audio = chunks_for(ASHA, silence(0.3), haan, silence(2.5))
    await pipeline(sarvam, listener).transcribe(MEETING, stream(audio), ListSink())

    over_the_agent = Interruption(DEFAULT_INTERRUPTION_TIMING)
    for signal in listener.heard_in_order:
        over_the_agent.hear(signal)
    assert over_the_agent.interrupted
    assert over_the_agent.phase is Phase.RESUMING


async def test_a_run_of_voice_ends_even_when_no_more_audio_arrives(sarvam: FakeSarvam) -> None:
    listener = Recording()

    async def muted_mid_word() -> AsyncIterator[AudioChunk]:
        async for chunk in stream(chunks_for(ASHA, silence(0.3), speech(0.12, seed=1))):
            yield chunk
        await until(lambda: any(run.over for run in listener.runs))

    await pipeline(sarvam, listener).transcribe(MEETING, muted_mid_word(), ListSink())

    assert [run.over for run in listener.runs] == [False, True]


async def test_noise_that_never_pauses_still_lets_a_question_end(sarvam: FakeSarvam) -> None:
    """The detector takes steady noise for voice; Sarvam finding no words in it settles it."""
    question, noise = speech(3.0, seed=90), speech(40.0, seed=91)
    sarvam.script(question, "CoCall, pricing kya hai?")
    asked: list[VoiceInvocation] = []

    async def voice_on(_meeting_id: MeetingId) -> bool:
        return True

    voice = VoiceListening(
        voice_on=voice_on,
        on_invocation=asked.append,
        per_sender=RateLimiter(3, 60.0),
        lifetimes=MeetingLifetimes(),
    )
    speaking = SpeechPipeline(
        SarvamPool(sarvam.url, API_KEY, 20, FAST), timing=FAST, listen=voice.listen
    )

    async def still_noisy() -> AsyncIterator[AudioChunk]:
        async for chunk in stream(chunks_for(ASHA, question, noise)):
            yield chunk
        await until(lambda: asked)
        assert not voice.floor(MEETING).held

    await speaking.transcribe(MEETING, still_noisy(), ListSink())

    assert [i.question for i in asked] == ["pricing kya hai?"]
