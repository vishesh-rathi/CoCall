"""Speaking over the Agent (ticket 35) and muting it (ticket 36), inside the backend: the real
`VoiceAnswers`, `VoicePages` and floor, a page that holds what it is sent until told to play it,
and participants' signals as the listener hands them on."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from app.speech.model import (
    BYTES_PER_SAMPLE,
    NoWordsHeard,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    VoicedFor,
    VoiceSignal,
)
from app.transcript.model import Participant, Utterance
from app.voice import Listening, answer, playback
from app.voice.answer import ANSWERED_IN_CHAT_WHEN_CUT_OFF, CUT_OFF
from app.voice.interruptions import InterruptionTiming
from app.voice.page import PageReport
from tests.fakes import synthesis
from tests.fakes.page_socket import FakePage
from tests.fakes.spoken_answers import Answering
from tests.voice.rig import ASHA, MEETING, RAVI, T0, TIMING, Rig, rig
from tests.waiting import until

ANSWER = ("Delivery is on the fifth. ", "Payment is on receipt.")
PAUSE_AFTER = InterruptionTiming().pause_after
BACKCHANNEL_MAX = InterruptionTiming().backchannel_max


class HeldPage(FakePage):
    """Starts each segment it is sent but plays no further until `play_through`; a pause or
    stop finds it halfway through the segment it is on."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: dict[int, int] = {}
        self.order: list[int] = []
        self.playing = False

    @property
    def controls(self) -> list[str]:
        return [t["type"] for t in self.texts if t["type"] != "state"]

    async def send_bytes(self, data: bytes) -> None:
        segment = int.from_bytes(data[:4], "big")
        self.segments.append((segment, data[4:]))
        if segment not in self.sent:
            self.order.append(segment)
            self.sent[segment] = 0
            if len(self.order) == 1:
                self._report("playing", segment)
        self.sent[segment] += len(data[4:]) // BYTES_PER_SAMPLE
        if self.playing:
            self._report("drained", segment, self.sent[segment])

    async def send_text(self, data: str) -> None:
        await super().send_text(data)
        kind = json.loads(data)["type"]
        if kind in ("pause", "stop") and self.order:
            first = self.order[0]
            self._report("paused" if kind == "pause" else "stopped", first, self.sent[first] // 2)
        elif kind == "stop":
            self._report("stopped", None)  # pyright: ignore[reportArgumentType]

    def play_through(self) -> None:
        self.playing = True
        for segment in self.order:
            self._report("playing", segment)
            self._report("drained", segment, self.sent[segment])


def voiced(ms: int, who: Participant = RAVI, *, over: bool = False) -> VoicedFor:
    return VoicedFor(MEETING, who, T0, timedelta(milliseconds=ms), over)


def said(text: str, seconds: float = 0.4, who: Participant = RAVI) -> list[VoiceSignal]:
    """Their text, then their pause, as the listener is told them."""
    end = T0 + timedelta(seconds=seconds)
    return [
        SpeechHeard(MEETING, who, text, "hi-IN", T0, end, opens_utterance=True),
        SpeakingPaused(MEETING, who, end),
    ]


def pause_over(*signals: VoiceSignal, who: Participant = RAVI) -> list[VoiceSignal]:
    ms = int(PAUSE_AFTER.total_seconds() * 1000)
    return [SpeakingBegan(MEETING, who, T0), voiced(90, who), voiced(ms + 10, who), *signals]


async def test_a_backchannel_pauses_the_agent_which_then_resumes_and_says_it_all() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over():
            r.voice.hear(signal)
        await until(lambda: "pause" in page.controls)
        for signal in said("haan"):
            r.voice.hear(signal)
        await until(lambda: "resume" in page.controls)
        await until(lambda: len(page.order) == 2)
        page.play_through()
        await asking

    assert page.controls == ["duck", "pause", "resume"]
    assert [u.text for u in r.recorded] == ["Delivery is on the fifth. Payment is on receipt."]
    assert r.chat.messages == []


async def test_noise_however_long_only_pauses_the_agent() -> None:
    """A dog barking for a second and a half is nobody taking the floor."""
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        end = T0 + timedelta(seconds=1.5)
        for signal in pause_over(
            voiced(1500),
            voiced(1500, over=True),
            NoWordsHeard(MEETING, RAVI, T0, end),
            SpeakingPaused(MEETING, RAVI, end),
        ):
            r.voice.hear(signal)
        await until(lambda: "resume" in page.controls)
        await until(lambda: len(page.order) == 2)
        page.play_through()
        await asking

    assert page.controls == ["duck", "pause", "resume"]
    assert [u.text for u in r.recorded] == ["Delivery is on the fifth. Payment is on receipt."]


async def test_real_speech_stops_it_for_good_keeping_only_what_was_heard() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        long = int(BACKCHANNEL_MAX.total_seconds() * 1000) + 10
        for signal in pause_over(voiced(long), *said("so about the other thing", 1.2)):
            r.voice.hear(signal)
        await asyncio.wait_for(asking, 2.0)

    assert page.controls == ["duck", "pause", "stop"]
    [heard] = r.recorded
    assert heard.text == f"Delivery is{CUT_OFF}"
    assert heard.by_agent
    assert r.chat.messages == []  # the room chose to move on
    assert page.states[-1] == "idle"


@pytest.mark.parametrize("words", ["ruko", "no no, the sixth", "Hey CoCall, and payment?"])
async def test_a_short_interruption_that_isnt_a_backchannel_stops_it_quietly(words: str) -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over(*said(words)):
            r.voice.hear(signal)
        await asyncio.wait_for(asking, 2.0)

    assert page.controls == ["duck", "pause", "stop"]
    assert r.recorded[0].text.endswith(CUT_OFF)
    assert r.chat.messages == []
    # No apology and nothing more said after the stop.
    assert len(page.order) <= 2


async def test_a_cough_only_ducks_it() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        r.voice.hear(voiced(90))
        r.voice.hear(voiced(150, over=True))
        await until(lambda: "unduck" in page.controls)
        await until(lambda: len(page.order) == 2)
        page.play_through()
        await asking

    assert page.controls == ["duck", "unduck"]
    assert not r.recorded[0].text.endswith(CUT_OFF)


async def test_after_a_backchannel_it_waits_for_the_floor_and_stops_if_it_never_comes() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over(*said("achha")):
            r.voice.hear(signal)
        r.floor.began(ASHA.key)  # someone else takes the floor and keeps it
        await asyncio.wait_for(asking, 2.0)

    assert page.controls == ["duck", "pause", "stop"]
    assert r.chat.messages == []


async def test_a_pause_nobody_decides_ends_in_a_stop() -> None:
    page = HeldPage()
    quick = replace(TIMING, interruptions=replace(InterruptionTiming(), decide_within_s=0.1))
    async with rig(Answering(*ANSWER), page=page, timing=quick) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over():
            r.voice.hear(signal)
        await asyncio.wait_for(asking, 2.0)

    assert page.controls == ["duck", "pause", "stop"]


async def test_speech_before_the_agent_makes_a_sound_is_the_floors_business_not_an_interruption(
) -> None:  # fmt: skip
    page = HeldPage()
    async with rig(Answering(*ANSWER, delay_s=0.1), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await asyncio.sleep(0.02)
        for signal in pause_over(voiced(900)):
            r.voice.hear(signal)
        await until(lambda: len(page.order) == 2)
        page.play_through()
        await asking

    assert page.controls == []
    assert len(r.recorded) == 1


async def test_interruptions_are_logged_with_timings_never_words(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.voice.answer")
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over(*said("ruko, secret words")):
            r.voice.hear(signal)
        await asyncio.wait_for(asking, 2.0)

    [line] = [m for m in caplog.messages if m.startswith("Interruption")]
    assert "210 ms of voice" in line and "stopped (speech)" in line
    assert "secret" not in caplog.text and "Delivery" not in caplog.text


async def test_speech_over_an_answer_already_heard_in_full_doesnt_lose_its_record() -> None:
    storing, stored = asyncio.Event(), asyncio.Event()

    async def slowly(_utterance: Utterance) -> None:
        storing.set()
        await stored.wait()

    async with rig(Answering(*ANSWER), store=slowly) as r:
        asking = asyncio.create_task(r.ask())
        await asyncio.wait_for(storing.wait(), 2.0)
        r.voice.hear(voiced(int(BACKCHANNEL_MAX.total_seconds() * 1000) + 10))
        await asyncio.sleep(0.05)
        stored.set()
        await asyncio.wait_for(asking, 2.0)

    assert [u.text for u in r.recorded] == ["Delivery is on the fifth. Payment is on receipt."]


async def test_a_sentence_resumed_near_its_end_is_waited_for_from_its_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(playback, "_HEARD_GRACE_S", 0.1)
    monkeypatch.setattr(synthesis, "SAMPLES_PER_CHAR", 400)  # 25 characters: 0.6 s

    class NearlyDone(HeldPage):
        async def send_text(self, data: str) -> None:
            self.texts.append(json.loads(data))
            if self.controls[-1:] == ["pause"]:
                [segment] = self.order
                self._report("paused", segment, self.sent[segment] * 9 // 10)

    page = NearlyDone()
    async with rig(Answering(ANSWER[0]), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: sum(page.sent.values()) == 25 * 400)
        for signal in pause_over(*said("haan")):
            r.voice.hear(signal)
        await until(lambda: "resume" in page.controls)
        await asyncio.sleep(0.4)  # the page is still saying the sentence again
        assert not asking.done()
        page.play_through()
        await asyncio.wait_for(asking, 2.0)

    assert [u.text for u in r.recorded] == ["Delivery is on the fifth."]


# Mute (ticket 36).


async def test_a_stop_in_the_last_sentence_reported_at_once_still_marks_the_answer_cut_off() -> (
    None
):
    page = HeldPage()
    async with rig(Answering(ANSWER[0]), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        await asyncio.sleep(0.05)  # all sent: the answer now only waits to be heard
        first = page.order[0]
        for signal in pause_over(*said("stop")):
            r.voice.hear(signal)
        # Before the answer itself has had a turn to act on the stop.
        await r.voice.on_report(MEETING, PageReport("stopped", first, page.sent[first] // 2))
        await asyncio.wait_for(asking, 2.0)

    [heard] = r.recorded
    assert heard.text == f"Delivery is{CUT_OFF}"


async def test_muting_mid_answer_stops_it_and_shows_muted() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        await r.voice.mute(MEETING, True)
        await asyncio.wait_for(asking, 2.0)

    assert page.controls == ["stop"]
    assert r.recorded[0].text.endswith(CUT_OFF)
    assert page.states[-1] == "muted"
    assert r.chat.messages == []


async def test_muting_while_it_thinks_drops_the_answer_without_a_sound() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER, delay_s=0.2), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await asyncio.sleep(0.02)
        await r.voice.mute(MEETING, True)
        await asyncio.wait_for(asking, 2.0)

    assert page.order == []
    assert r.recorded == [] and r.chat.messages == []
    assert page.states[-1] == "muted"


async def test_a_meeting_ending_mid_answer_stops_it_and_drops_the_questions_queued_behind() -> None:
    page = HeldPage()
    answering = Answering(*ANSWER)
    async with rig(answering, page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        queued = asyncio.create_task(r.ask())
        await r.lifetimes.over(MEETING)
        await asyncio.wait_for(asyncio.gather(asking, queued), 2.0)

    assert page.controls == ["stop"]
    assert len(answering.asked) == 1
    assert [u.text for u in r.recorded] == [r.recorded[0].text]
    assert r.recorded[0].text.endswith(CUT_OFF)
    assert r.chat.messages == []


async def test_while_muted_spoken_questions_are_ignored_until_unmuted() -> None:
    page = FakePage()
    answering = Answering("On the fifth.")
    async with rig(answering, page=page) as r:
        await r.voice.mute(MEETING, True)
        await r.ask()
        assert answering.asked == []
        assert r.voice.is_muted(MEETING)

        await r.voice.mute(MEETING, False)
        await r.ask()

    assert len(answering.asked) == 1
    assert page.states == ["idle", "muted", "idle", "thinking", "speaking", "idle"]


async def test_finishing_a_question_before_the_answer_plays_doesnt_stop_it() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER, delay_s=0.4), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await asyncio.sleep(0.1)
        for signal in pause_over(*said("CoCall")):
            r.voice.hear(signal)
        await until(lambda: len(page.order) == 2, within_s=3.0)
        page.play_through()
        await asking

    assert page.controls == []
    assert [u.text for u in r.recorded] == ["Delivery is on the fifth. Payment is on receipt."]


async def test_the_wake_phrase_alone_chimes_and_shows_listening_when_the_agent_is_at_rest() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        await r.voice.show_listening(Listening(MEETING, RAVI, listening=True))
        await r.voice.show_listening(Listening(MEETING, RAVI, listening=False))

    assert page.controls == ["chime"]
    assert [t["state"] for t in page.texts if t["type"] == "state"][-2:] == ["listening", "idle"]


async def test_the_name_said_again_after_a_question_never_chimes_over_the_answer() -> None:
    page = HeldPage()
    async with rig(Answering("On the fifth.", delay_s=0.3), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await asyncio.sleep(0.05)
        await r.voice.show_listening(Listening(MEETING, ASHA, listening=True))
        await r.voice.show_listening(Listening(MEETING, ASHA, listening=False))
        await until(lambda: page.order)
        page.play_through()
        await asking

    assert page.controls == []
    states = [t["state"] for t in page.texts if t["type"] == "state"]
    assert "listening" not in states
    assert states[-1] == "idle"


async def interrupted_by(
    r: Rig, page: HeldPage, heard: str, *, who: Participant = RAVI, then: str | None
) -> None:
    """Asha's answer, spoken over by `who` once it is playing, who then asks `then`."""
    asking = asyncio.create_task(r.ask())
    await until(lambda: len(page.order) == 2)
    for signal in pause_over(*said(heard, who=who), who=who):
        r.voice.hear(signal)
    if then is not None:
        page.playing = True
        await r.ask(then, who=who)
    await asking


@pytest.mark.parametrize("heard", ["CoCall, what about support?", "One more thing.", "CoCall"])
async def test_an_answer_another_persons_question_cuts_off_reaches_its_asker_in_chat(
    heard: str,
) -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        await interrupted_by(r, page, heard, then="what about support?")

    whole = "Delivery is on the fifth. Payment is on receipt."
    assert r.chat.messages == [f"To Asha: {whole} {ANSWERED_IN_CHAT_WHEN_CUT_OFF}"]
    assert r.recorded[0].text.endswith(CUT_OFF)


async def test_an_answer_cut_off_while_it_is_still_written_is_posted_whole() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER, between_s=0.1), page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        for signal in pause_over(*said("CoCall, what about support?")):
            r.voice.hear(signal)
        page.playing = True
        await r.ask("what about support?", who=RAVI)
        await asking

    [message] = r.chat.messages
    assert "Payment is on receipt." in message


@pytest.mark.parametrize("heard", ["stop", "CoCall, stop", "I don't agree with that."])
async def test_an_answer_stopped_without_a_question_stays_stopped(heard: str) -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        await interrupted_by(r, page, heard, then=None)

    assert r.chat.messages == []


async def test_a_question_after_telling_it_to_stop_doesnt_bring_the_answer_back() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        await interrupted_by(r, page, "CoCall, stop", then="what about support?")

    assert r.chat.messages == []


async def test_ones_own_next_question_moves_on_from_ones_answer() -> None:
    page = HeldPage()
    async with rig(Answering(*ANSWER), page=page) as r:
        await interrupted_by(r, page, "CoCall, no, support?", who=ASHA, then="no, support?")

    assert r.chat.messages == []


async def test_a_cut_off_answer_that_may_no_longer_be_shared_isnt_posted() -> None:
    page = HeldPage()
    answering = Answering(*ANSWER)
    async with rig(answering, page=page) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: len(page.order) == 2)
        for signal in pause_over(*said("CoCall, what about support?")):
            r.voice.hear(signal)
        answering.shareable = False
        await r.ask("what about support?", who=RAVI)
        await asking

    assert r.chat.messages == []


async def test_bulbul_failing_leaves_an_answer_cut_off_then_still_written_to_its_end() -> None:
    page = HeldPage()
    scripted = Answering("One. ", "Two. ", "Three.", between_s=0.2)
    async with rig(scripted, page=page, bulbul=synthesis.FakeBulbul(fail_on_segment=2)) as r:
        asking = asyncio.create_task(r.ask())
        await until(lambda: page.order)
        await asyncio.sleep(0.25)  # Bulbul has failed; the model is still writing
        for signal in pause_over(*said("CoCall, what about support?")):
            r.voice.hear(signal)
        page.playing = True
        await r.ask("what about support?", who=RAVI)
        await asking

    assert f"To Asha: One. Two. Three. {ANSWERED_IN_CHAT_WHEN_CUT_OFF}" in r.chat.messages


class FirstAnswerHeld(Answering):
    """The first answer asked for is written only as far as its first sentence until `let`."""

    def __init__(self) -> None:
        super().__init__(*ANSWER)
        self.let = asyncio.Event()

    async def _stream(
        self, on_searching: Callable[[], Awaitable[None]] | None
    ) -> AsyncIterator[str]:
        held = len(self.asked) == 1
        for n, delta in enumerate(self.deltas):
            if n and held:
                await self.let.wait()
            yield delta


async def test_one_question_cutting_off_two_answers_survives_one_expiring_meanwhile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(answer, "_CUT_OFF_WITHIN_S", 0.4)
    page, scripted = HeldPage(), FirstAnswerHeld()
    async with rig(scripted, page=page) as r:
        for spoken_over in (1, 2):
            asking = asyncio.create_task(r.ask())
            await until(lambda n=spoken_over: len(scripted.asked) == n)
            await until(lambda: r.page.states[-1] == "speaking")
            await asyncio.sleep(0.05)
            for signal in pause_over(*said("One more thing.")):
                r.voice.hear(signal)
            await asking
        page.playing = True
        cutting_in = asyncio.create_task(r.ask("what about support?", who=RAVI))
        await asyncio.sleep(0.5)
        await r.ask("and payment?", who=Participant("3", "Neha"))
        scripted.let.set()
        await cutting_in
