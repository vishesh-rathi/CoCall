import itertools
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import anyio
import pytest

from app.sarvam.stt import SarvamAuthError, SarvamPool, SarvamUnavailableError
from app.speech import SpeechPipeline, StreamTiming
from app.speech.detection import DetectionTiming
from app.speech.pipeline import SpeakerLimits
from app.speech.recognition import Final
from app.transcript.model import Participant, Utterance
from tests.fakes.utterance_sink import ListSink
from tests.speech.audio import MEETING_START, Pause, chunks_for, interleave, silence, speech, stream
from tests.speech.fake_sarvam import API_KEY, BYTES_PER_SECOND, FakeSarvam, running_fake_sarvam

TURN_PAUSE = DetectionTiming().turn_pause
QUIET_TAIL_S = SpeakerLimits().quiet_tail.total_seconds()
PRE_ROLL_S = 0.6
VAD_SLACK_S = 0.2
"""webrtcvad keeps calling a few frames voiced after speech stops."""

pytestmark = pytest.mark.asyncio(loop_scope="session")

ASHA = Participant(key="100", name="Asha")
RAVI = Participant(key="200", name="Ravi")
MEETING = uuid4()
FAST = replace(StreamTiming(), open_spacing_s=0.05, retry_backoff_s=0.05)


@pytest.fixture
async def sarvam() -> AsyncIterator[FakeSarvam]:
    async with running_fake_sarvam() as fake:
        yield fake


def pipeline(sarvam: FakeSarvam, timing: StreamTiming = FAST, max_streams: int = 20):
    return SpeechPipeline(SarvamPool(sarvam.url, API_KEY, max_streams, timing), timing=timing)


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


async def test_a_pause_mid_sentence_stays_inside_one_utterance(sarvam: FakeSarvam) -> None:
    first_half = speech(2.0, seed=30)
    sarvam.script(first_half, "Main jo bhi bolta hoon, woh Panel mein dikhta hai")
    sink = ListSink()

    audio = chunks_for(ASHA, first_half, silence(1.5), speech(1.0, seed=31), silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    [utterance] = sink.utterances
    assert close_to(utterance.ended_at, MEETING_START + timedelta(seconds=4.5))


async def test_a_gap_in_delivered_audio_counts_as_a_pause(sarvam: FakeSarvam) -> None:
    # 0.99 s is a whole number of detection frames, so no partial frame waits across the gap.
    before, after = speech(0.99, seed=32), speech(1.0, seed=33)
    sarvam.script(before, "Pehle")
    sarvam.script(after, "Baad mein")
    sink = ListSink()

    resumed = MEETING_START + timedelta(seconds=0.99) + TURN_PAUSE
    audio = chunks_for(ASHA, before) + chunks_for(ASHA, after, silence(2.5), start=resumed)
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Pehle", "Baad mein"]
    assert close_to(sink.utterances[1].started_at, resumed)


async def test_a_monologue_longer_than_sarvam_takes_at_once_stays_one_utterance(
    sarvam: FakeSarvam,
) -> None:
    # Sarvam hears it in two pieces, split somewhere in the filler, and each comes back as text.
    opening, filler, closing = speech(11.5, seed=34), speech(4.0, seed=35), speech(4.0, seed=36)
    sarvam.script(opening, "Pehle main pricing samjhata hoon,")
    sarvam.script(closing, "phir rollout ki baat karte hain.")
    sink = ListSink()

    audio = chunks_for(ASHA, opening, filler, closing, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    [utterance] = sink.utterances
    assert utterance.text == "Pehle main pricing samjhata hoon, phir rollout ki baat karte hain."
    assert close_to(utterance.started_at, MEETING_START)
    assert close_to(utterance.ended_at, MEETING_START + timedelta(seconds=19.5))
    [connection] = sarvam.accepted
    assert connection.events.count("speech_start") == 2


async def test_a_bare_cocall_saaras_adds_on_a_quiet_tail_is_left_out_of_the_utterance(
    sarvam: FakeSarvam,
) -> None:
    opening, filler, closing = speech(11.5, seed=34), speech(4.0, seed=35), speech(4.0, seed=36)
    sarvam.script(opening, "कोकॉल, क्या तुम राय दे सकते हो? को कॉल।")
    sarvam.script(closing, "CoCall.")
    sink = ListSink()

    audio = chunks_for(ASHA, opening, filler, closing, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    [utterance] = sink.utterances
    assert utterance.text == "कोकॉल, क्या तुम राय दे सकते हो?"


async def test_a_pause_between_sentences_ends_a_long_utterance(sarvam: FakeSarvam) -> None:
    # Over twenty seconds, split for Sarvam in the filler like the monologue above.
    opening, filler, closing = speech(11.5, seed=37), speech(4.0, seed=38), speech(5.5, seed=40)
    sarvam.script(opening, "Ek.")
    sarvam.script(closing, "Do.")
    afterthought = speech(1.0, seed=39)
    sarvam.script(afterthought, "Teen.")
    sink = ListSink()

    audio = chunks_for(ASHA, opening, filler, closing, silence(1.0), afterthought, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    # Cut for Sarvam mid-word at the piece limit: "Ek." was no sentence's end.
    assert [u.text for u in sink.utterances] == ["Ek Do.", "Teen."]


async def test_streams_open_in_transcribe_mode_with_auto_language_detection(
    sarvam: FakeSarvam,
) -> None:
    audio = chunks_for(ASHA, speech(1.0, seed=2), silence(1.0))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink())

    [connection] = sarvam.accepted
    assert connection.headers["api-subscription-key"] == API_KEY
    assert connection.query["model"] == "saaras:v4"
    assert connection.query["mode"] == "transcribe"
    assert connection.query["language_code"] == "auto"


async def test_streams_carry_the_meetings_keyterms_as_they_are_when_each_opens(
    sarvam: FakeSarvam,
) -> None:
    async def keyterms() -> list[str]:
        return ["Acme Cloud", "Priya"]

    audio = chunks_for(ASHA, speech(1.0, seed=2), silence(1.0))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink(), keyterms=keyterms)

    [connection] = sarvam.accepted
    assert json.loads(connection.query["keyterms"]) == ["Acme Cloud", "Priya"]


async def test_no_keyterms_sends_none(sarvam: FakeSarvam) -> None:
    async def no_keyterms() -> list[str]:
        return []

    audio = chunks_for(ASHA, speech(1.0, seed=2), silence(1.0))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), ListSink(), keyterms=no_keyterms)

    [connection] = sarvam.accepted
    assert "keyterms" not in connection.query


async def test_keyterms_that_cant_be_read_dont_stop_transcription(sarvam: FakeSarvam) -> None:
    async def broken() -> list[str]:
        raise ConnectionError("database unreachable")

    sarvam.script(speech(1.0, seed=2), "Namaste")
    audio = chunks_for(ASHA, speech(1.0, seed=2), silence(3.0))
    sink = ListSink()
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink, keyterms=broken)

    assert [u.text for u in sink.utterances] == ["Namaste"]
    assert "keyterms" not in sarvam.accepted[0].query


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
    timing = replace(StreamTiming(), open_spacing_s=0.3, retry_backoff_s=0.05)
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), ListSink())

    opened = sorted(c.opened_at for c in sarvam.connections)
    assert len(opened) == 3
    assert all(later - earlier >= 0.29 for earlier, later in itertools.pairwise(opened))


async def test_speakers_queue_for_a_stream_when_the_pool_is_full(sarvam: FakeSarvam) -> None:
    asha_clip, ravi_clip = speech(1.0, seed=6), speech(1.0, seed=7)
    sarvam.script(asha_clip, "Main pehle")
    sarvam.script(ravi_clip, "Main baad mein")
    sink = ListSink()
    timing = replace(
        StreamTiming(),
        open_spacing_s=0.05,
        retry_backoff_s=0.05,
        keepalive_s=0.05,
        warm_ttl_s=0.1,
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
    timing = replace(StreamTiming(), open_spacing_s=0.01, retry_backoff_s=0.01, max_open_attempts=2)
    sink = ListSink()

    audio = chunks_for(ASHA, speech(1.0, seed=8), silence(1.0))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), sink)

    assert sink.utterances == []
    assert "Dropping part of an Utterance by participant " in caplog.text


async def test_an_inactivity_close_does_not_lose_later_speech(sarvam: FakeSarvam) -> None:
    later = speech(1.0, seed=9)
    sarvam.script(later, "Wapas aa gaya")
    sarvam.inactivity_timeout_s = 0.2
    timing = replace(StreamTiming(), open_spacing_s=0.01, retry_backoff_s=0.01, keepalive_s=60)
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


async def test_a_piece_whose_stream_closes_before_its_final_is_sent_again_on_a_new_one(
    sarvam: FakeSarvam,
) -> None:
    opening, filler, closing = speech(11.5, seed=41), speech(4.0, seed=42), speech(4.0, seed=43)
    sarvam.script(opening, "Kho gaya")
    sarvam.script(closing, "Bacha hua")
    sarvam.crash_at_first_speech_end = True
    sink = ListSink()

    audio = chunks_for(ASHA, opening, filler, closing, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Kho gaya Bacha hua"]
    assert len(sarvam.accepted) == 2


async def test_a_recent_speakers_stream_is_kept_warm_with_pings(sarvam: FakeSarvam) -> None:
    sarvam.inactivity_timeout_s = 0.3
    timing = replace(StreamTiming(), open_spacing_s=0.01, keepalive_s=0.1, warm_ttl_s=5.0)

    audio = chunks_for(ASHA, speech(1.0, seed=11), silence(2.5), Pause(0.8), speech(1.0, seed=12))
    await pipeline(sarvam, timing).transcribe(MEETING, stream(audio), ListSink())

    [connection] = sarvam.connections
    assert "ping" in connection.events
    assert "<inactivity_timeout>" not in connection.events
    assert connection.events.count("speech_start") == 2


async def test_a_stream_is_closed_after_the_speaker_has_been_quiet_a_while(
    sarvam: FakeSarvam,
) -> None:
    timing = replace(StreamTiming(), open_spacing_s=0.01, keepalive_s=0.05, warm_ttl_s=0.2)

    audio = chunks_for(ASHA, speech(1.0, seed=13), silence(2.5), Pause(0.6), speech(1.0, seed=14))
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
    # Speech, plus each Utterance's pre-roll and a short quiet tail: never the silences after.
    assert 3.0 <= billed_by_fake <= 3.0 + 2 * (PRE_ROLL_S + QUIET_TAIL_S + VAD_SLACK_S)
    assert report.streams_opened == 2


async def test_an_invalid_api_key_fails_loudly(sarvam: FakeSarvam) -> None:
    bad_key = SpeechPipeline(SarvamPool(sarvam.url, "wrong", 20, FAST), timing=FAST)

    audio = chunks_for(ASHA, speech(1.0, seed=17), silence(1.0))
    with pytest.raises(ExceptionGroup) as raised:
        await bad_key.transcribe(MEETING, stream(audio), ListSink())

    assert raised.group_contains(SarvamAuthError)


async def test_garbled_sarvam_messages_are_ignored_and_the_utterance_still_arrives(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.0, seed=21)
    sarvam.script(clip, "Pricing pe baat karte hain")
    sarvam.garbled_before_finals = True
    sink = ListSink()

    await pipeline(sarvam).transcribe(MEETING, stream(chunks_for(ASHA, clip, silence(1.5))), sink)

    assert [u.text for u in sink.utterances] == ["Pricing pe baat karte hain"]


class FailingOnceSink(ListSink):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    async def accept(self, utterance: Utterance) -> None:
        if not self.failed:
            self.failed = True
            raise RuntimeError("database unreachable")
        await super().accept(utterance)


async def test_a_failed_delivery_loses_one_utterance_not_the_meeting(
    sarvam: FakeSarvam, caplog: pytest.LogCaptureFixture
) -> None:
    first, second = speech(1.0, seed=60), speech(1.0, seed=61)
    sarvam.script(first, "Pehla")
    sarvam.script(second, "Doosra")
    sink = FailingOnceSink()

    audio = chunks_for(ASHA, first, silence(2.5), second, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Doosra"]
    assert "Couldn't record an Utterance by participant " in caplog.text


async def test_speakers_past_the_limit_are_not_transcribed(
    sarvam: FakeSarvam, caplog: pytest.LogCaptureFixture
) -> None:
    asha, ravi = speech(1.0, seed=62), speech(1.0, seed=63)
    sarvam.script(asha, "Asha bolti hai")
    sarvam.script(ravi, "Ravi bolta hai")
    sink = ListSink()
    one = SpeakerLimits(max_speakers=1, backlog_bytes=10 * BYTES_PER_SECOND)

    audio = interleave(chunks_for(ASHA, asha, silence(2.5)), chunks_for(RAVI, ravi, silence(2.5)))
    transcriber = SpeechPipeline(SarvamPool(sarvam.url, API_KEY, 20, FAST), timing=FAST, limits=one)
    await transcriber.transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Asha bolti hai"]
    assert "not transcribing participant " in caplog.text


async def test_a_piece_whose_text_never_comes_is_given_up_without_holding_the_meeting(
    sarvam: FakeSarvam, caplog: pytest.LogCaptureFixture
) -> None:
    sarvam.withhold_finals = True
    sink = ListSink()
    patient = replace(FAST, final_timeout_s=0.3)

    # The call goes on past the wait, so the piece is given up on while it does.
    audio = chunks_for(ASHA, speech(1.0, seed=64), silence(2.5), Pause(0.8))
    with anyio.fail_after(5):
        await pipeline(sarvam, patient).transcribe(MEETING, stream(audio), sink)

    assert sink.utterances == []
    assert "No text within 0.3s" in caplog.text


async def test_a_network_failure_opening_a_stream_is_retried_then_drops_only_that_speech(
    caplog: pytest.LogCaptureFixture,
) -> None:
    unreachable = "ws://127.0.0.1:9/speech-to-text-realtime/ws"
    timing = replace(FAST, retry_backoff_s=0.01, max_open_attempts=2, reply_timeout_s=0.5)
    sink = ListSink()

    audio = chunks_for(ASHA, speech(1.0, seed=65), silence(2.5))
    transcriber = SpeechPipeline(SarvamPool(unreachable, API_KEY, 1, timing), timing=timing)
    await transcriber.transcribe(MEETING, stream(audio), sink)

    assert sink.utterances == []
    assert "couldn't connect" in caplog.text
    assert "Dropping part of an Utterance by participant " in caplog.text


async def test_waiting_for_a_free_stream_gives_up_after_the_slot_wait(sarvam: FakeSarvam) -> None:
    timing = replace(FAST, slot_wait_s=0.1)
    pool = SarvamPool(sarvam.url, API_KEY, 1, timing)

    async def ignore(_final: Final) -> None:
        return None

    held = await pool.open(ignore)
    try:
        assert pool.contended is False
        with pytest.raises(SarvamUnavailableError, match="no free Sarvam stream"):
            await pool.open(ignore)
    finally:
        await held.end()


async def test_the_quiet_before_an_utterance_ends_is_not_sent_past_a_short_tail(
    sarvam: FakeSarvam,
) -> None:
    clip = speech(1.5, seed=74)
    sarvam.script(clip, "Theek hai")
    sink = ListSink()

    audio = chunks_for(ASHA, clip, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Theek hai"]
    [connection] = sarvam.accepted
    [sent] = connection.utterances
    assert clip in sent
    after = sent[sent.find(clip) + len(clip) :]
    assert not any(after)
    assert len(after) / BYTES_PER_SECOND <= QUIET_TAIL_S + VAD_SLACK_S


async def test_a_pause_between_words_inside_an_utterance_is_sent_whole(sarvam: FakeSarvam) -> None:
    before, after = speech(1.0, seed=75), speech(1.0, seed=76)
    sarvam.script(before, "Pehle")
    sink = ListSink()

    audio = chunks_for(ASHA, before, silence(1.2), after, silence(2.5))
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    [connection] = sarvam.accepted
    [sent] = connection.utterances
    assert before + silence(1.2) + after in sent


async def test_a_stream_aborted_as_soon_as_it_opens_gives_its_slot_back(sarvam: FakeSarvam) -> None:
    pool = SarvamPool(sarvam.url, API_KEY, max_streams=1, timing=replace(FAST, slot_wait_s=0.5))

    async def ignore(_final: Final) -> None:
        pass

    first = await pool.open(ignore)
    first.abort()  # before its reader has run at all

    second = await pool.open(ignore)
    second.abort()


async def test_an_utterance_keeps_its_answered_pieces_when_the_audio_ends_before_the_rest(
    sarvam: FakeSarvam,
) -> None:
    first, second = speech(9.0, seed=90), speech(2.0, seed=91)
    sarvam.script(first, "Pehle nau second")
    sarvam.script(second, "aur baaki")
    sarvam.answers_before_failing = 1
    sink = ListSink()

    audio = chunks_for(ASHA, first, silence(0.4), second)
    await pipeline(sarvam).transcribe(MEETING, stream(audio), sink)

    assert [u.text for u in sink.utterances] == ["Pehle nau second"]


async def test_giving_up_on_a_stream_does_not_wait_out_one_more_backoff(sarvam: FakeSarvam) -> None:
    slow = replace(FAST, max_open_attempts=1, retry_backoff_s=10.0)
    sarvam.reject_next(1)

    async def ignore(_final: Final) -> None:
        pass

    with anyio.fail_after(2):
        with pytest.raises(SarvamUnavailableError):
            await SarvamPool(sarvam.url, API_KEY, 1, slow).open(ignore)
