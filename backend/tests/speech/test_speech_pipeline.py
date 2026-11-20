import itertools
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from audio import MEETING_START, Pause, chunks_for, interleave, silence, speech, stream
from fake_sarvam import API_KEY, BYTES_PER_SECOND, FakeSarvam, running_fake_sarvam

from cocall.speech import SarvamAuthError, SpeechPipeline, StreamTiming
from cocall.transcript.model import Participant, Utterance

pytestmark = pytest.mark.asyncio(loop_scope="session")

ASHA = Participant(key="100", name="Asha")
RAVI = Participant(key="200", name="Ravi")
MEETING = uuid4()
FAST = StreamTiming(open_spacing_s=0.05, retry_backoff_s=0.05)


class ListSink:
    def __init__(self) -> None:
        self.utterances: list[Utterance] = []

    async def accept(self, utterance: Utterance) -> None:
        self.utterances.append(utterance)


@pytest.fixture
async def sarvam() -> AsyncIterator[FakeSarvam]:
    async with running_fake_sarvam() as fake:
        yield fake


def pipeline(sarvam: FakeSarvam, timing: StreamTiming = FAST, max_streams: int = 20):
    return SpeechPipeline(url=sarvam.url, api_key=API_KEY, max_streams=max_streams, timing=timing)


def close_to(actual: datetime, expected: datetime, tolerance_ms: int = 150) -> bool:
    return abs(actual - expected) <= timedelta(milliseconds=tolerance_ms)


async def test_speech_becomes_an_utterance_with_speaker_text_language_and_times(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.5, seed=1)
    sarvam.script(clip, "Pricing thoda kam karo", language="hi-IN")
    sink = ListSink()

    audio = chunks_for(ASHA, silence(1.0), clip, silence(1.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    [utterance] = sink.utterances
    assert utterance.meeting_id == MEETING
    assert utterance.participant == ASHA
    assert utterance.text == "Pricing thoda kam karo"
    assert utterance.language == "hi-IN"
    assert close_to(utterance.started_at, MEETING_START + timedelta(seconds=1.0))
    assert close_to(utterance.ended_at, MEETING_START + timedelta(seconds=2.5))


async def test_streams_open_in_codemix_with_auto_language_detection_and_keyterms(
    sarvam: FakeSarvam,
) -> None:
    audio = chunks_for(ASHA, speech(1.0, seed=2), silence(1.0))
    await pipeline(sarvam).transcribe(
        MEETING, stream(audio), ListSink(), keyterms=["CoCall", "Saaras"]
    )

    [connection] = sarvam.accepted
    assert connection.headers["api-subscription-key"] == API_KEY
    assert connection.query["model"] == "saaras:v4"
    assert connection.query["mode"] == "codemix"
    assert connection.query["language_code"] == "auto"
    assert connection.query["keyterms"] == '["CoCall", "Saaras"]'


async def test_silent_participants_open_no_stream(sarvam: FakeSarvam) -> None:
    audio = chunks_for(RAVI, silence(5.0))
    report = await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink())

    assert sarvam.connections == []
    assert report.streams_opened == 0


async def test_each_utterance_is_attributed_to_the_participant_who_spoke_it(
    sarvam: FakeSarvam,
) -> None:
    asha_clip, ravi_clip = speech(1.0, seed=3), speech(1.0, seed=4)
    sarvam.script(asha_clip, "Hello Ravi")
    sarvam.script(ravi_clip, "Haan bolo")
    sink = ListSink()

    audio = interleave(
        chunks_for(ASHA, asha_clip, silence(3.0)),
        chunks_for(RAVI, silence(1.5), ravi_clip, silence(1.5)),
    )
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    spoken = {(u.participant.name, u.text) for u in sink.utterances}
    assert spoken == {("Asha", "Hello Ravi"), ("Ravi", "Haan bolo")}


async def test_burst_rejections_are_retried_without_losing_the_first_word(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.0, seed=5)
    sarvam.script(clip, "Pehla shabd bhi suna")
    sarvam.reject_next(2)
    sink = ListSink()

    audio = chunks_for(ASHA, silence(0.5), clip, silence(1.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [c.rejected for c in sarvam.connections] == [True, True, False]
    assert [u.text for u in sink.utterances] == ["Pehla shabd bhi suna"]


async def test_streams_are_opened_at_least_the_open_spacing_apart(sarvam: FakeSarvam) -> None:
    people = [Participant(key=str(n), name=f"P{n}") for n in range(3)]
    audio = interleave(
        *(chunks_for(p, speech(1.0, seed=10 + n), silence(1.0)) for n, p in enumerate(people))
    )
    timing = StreamTiming(open_spacing_s=0.3, retry_backoff_s=0.05)
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), ListSink())

    opened = sorted(c.opened_at for c in sarvam.connections)
    assert len(opened) == 3
    assert all(later - earlier >= 0.29 for earlier, later in itertools.pairwise(opened))


async def test_speakers_queue_for_a_stream_when_the_pool_is_full(sarvam: FakeSarvam) -> None:
    asha_clip, ravi_clip = speech(1.0, seed=6), speech(1.0, seed=7)
    sarvam.script(asha_clip, "Main pehle")
    sarvam.script(ravi_clip, "Main baad mein")
    sink = ListSink()
    timing = StreamTiming(
        open_spacing_s=0.05, retry_backoff_s=0.05, keepalive_s=0.05, warm_ttl_s=0.1
    )

    audio = interleave(
        chunks_for(ASHA, asha_clip, silence(1.0)),
        chunks_for(RAVI, ravi_clip, silence(1.0)),
    )
    await pipeline(sarvam, timing, max_streams=1).transcribe(MEETING, stream(audio), sink)

    assert sarvam.max_concurrent == 1
    assert {u.text for u in sink.utterances} == {"Main pehle", "Main baad mein"}


async def test_an_utterance_is_dropped_and_logged_when_sarvam_keeps_rejecting(
    sarvam: FakeSarvam, caplog: pytest.LogCaptureFixture
) -> None:
    sarvam.reject_next(100)
    timing = StreamTiming(open_spacing_s=0.01, retry_backoff_s=0.01, max_open_attempts=2)
    sink = ListSink()

    audio = chunks_for(ASHA, speech(1.0, seed=8), silence(1.0))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), sink)

    assert sink.utterances == []
    assert "Dropping an Utterance by Asha" in caplog.text


async def test_an_inactivity_close_does_not_lose_later_speech(sarvam: FakeSarvam) -> None:
    later = speech(1.0, seed=9)
    sarvam.script(later, "Wapas aa gaya")
    sarvam.inactivity_timeout_s = 0.2
    timing = StreamTiming(open_spacing_s=0.01, retry_backoff_s=0.01, keepalive_s=60)
    sink = ListSink()

    audio = chunks_for(ASHA, speech(1.0, seed=10), silence(1.0), Pause(0.5), later, silence(1.0))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), sink)

    assert "<inactivity_timeout>" in sarvam.accepted[0].events
    assert [u.text for u in sink.utterances] == ["Wapas aa gaya"]


async def test_a_stream_dropped_mid_utterance_is_reopened_and_the_utterance_replayed(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.5, seed=18)
    sarvam.script(clip, "Beech mein toota")
    sarvam.crash_once_after_bytes = 16_000
    sink = ListSink()

    audio = chunks_for(ASHA, clip, silence(1.0))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert len(sarvam.accepted) == 2
    assert [u.text for u in sink.utterances] == ["Beech mein toota"]


async def test_a_recent_speakers_stream_is_kept_warm_with_pings(sarvam: FakeSarvam) -> None:
    sarvam.inactivity_timeout_s = 0.3
    timing = StreamTiming(open_spacing_s=0.01, keepalive_s=0.1, warm_ttl_s=5.0)

    audio = chunks_for(ASHA, speech(1.0, seed=11), silence(1.0), Pause(0.8), speech(1.0, seed=12))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), ListSink())

    [connection] = sarvam.connections
    assert "ping" in connection.events
    assert "<inactivity_timeout>" not in connection.events
    assert connection.events.count("speech_start") == 2


async def test_a_stream_is_closed_after_the_speaker_has_been_quiet_a_while(
    sarvam: FakeSarvam,
) -> None:
    timing = StreamTiming(open_spacing_s=0.01, keepalive_s=0.05, warm_ttl_s=0.2)

    audio = chunks_for(ASHA, speech(1.0, seed=13), silence(1.0), Pause(0.6), speech(1.0, seed=14))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), ListSink())

    first, second = sarvam.connections
    assert first.events[-1] == "end"
    assert first.closed_at is not None and first.closed_at < second.opened_at


async def test_the_report_compares_billed_audio_with_meeting_length(sarvam: FakeSarvam) -> None:
    audio = interleave(
        chunks_for(ASHA, speech(2.0, seed=15), silence(8.0)),
        chunks_for(RAVI, silence(5.0), speech(1.0, seed=16), silence(4.0)),
    )
    report = await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink())

    billed_by_fake = sum(len(c.audio) for c in sarvam.accepted) / BYTES_PER_SECOND
    assert report.meeting_length == timedelta(seconds=10)
    assert report.billed_audio.total_seconds() == pytest.approx(billed_by_fake)
    assert 3.0 <= billed_by_fake < 6.0
    assert report.streams_opened == 2


async def test_an_invalid_api_key_fails_loudly(sarvam: FakeSarvam) -> None:
    bad_key = SpeechPipeline(url=sarvam.url, api_key="wrong", max_streams=20, timing=FAST)

    audio = chunks_for(ASHA, speech(1.0, seed=17), silence(1.0))
    with pytest.raises(ExceptionGroup) as raised:
        await bad_key.transcribe(MEETING, stream(audio), ListSink())

    assert raised.group_contains(SarvamAuthError)
