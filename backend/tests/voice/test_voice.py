"""`Voice`, as the app wires it: speech heard through `listen`, answers out through the page."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import anyio

from app.core.lifetimes import MeetingLifetimes
from app.core.rate_limit import RateLimiter
from app.speech.model import (
    NoWordsHeard,
    SpeakingBegan,
    SpeakingPaused,
    SpeechHeard,
    SpeechListener,
    VoicedFor,
)
from app.transcript.live import Live
from app.transcript.model import MeetingId, Participant, Utterance
from app.voice import AnswerTiming, Voice, VoiceState
from app.voice.answering import ANSWERED_IN_CHAT_WHILE_BUSY
from tests.fakes.chat import FakeChat
from tests.fakes.page_socket import FakePage
from tests.fakes.spoken_answers import Answering
from tests.fakes.synthesis import FakeBulbul, pcm_for
from tests.waiting import until

MEETING = uuid4()
ASHA = Participant("1", "Asha")
RAVI = Participant("2", "Ravi")
NEHA = Participant("3", "Neha")
T0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
TIMING = AnswerTiming(floor_gap_s=0.0, floor_wait_s=0.5, queue_max_s=2.0)


@dataclass
class Rig:
    voice: Voice
    page: FakePage
    bulbul: FakeBulbul
    chat: FakeChat
    recorded: list[Utterance]
    serving: asyncio.Task[None]
    lifetimes: MeetingLifetimes
    feed: Live[VoiceState]

    async def listener(self) -> SpeechListener:
        listener = await self.voice.listen(MEETING)
        assert listener is not None
        return listener


@asynccontextmanager
async def rig(
    answering: Answering, *, voice_on: bool = True, timing: AnswerTiming = TIMING
) -> AsyncGenerator[Rig]:
    bulbul, page, chat = FakeBulbul(), FakePage(), FakeChat()
    recorded: list[Utterance] = []
    lifetimes = MeetingLifetimes()
    feed = Live[VoiceState]()

    async def record(utterance: Utterance) -> None:
        recorded.append(utterance)

    async def is_voice_on(_meeting_id: MeetingId) -> bool:
        return voice_on

    async with anyio.create_task_group() as background:
        voice = Voice(
            answers=answering,
            tts=bulbul,
            chat=chat,
            record=record,
            voice_on=is_voice_on,
            per_meeting=RateLimiter(10, 60.0),
            per_sender=RateLimiter(10, 60.0),
            feed=feed,
            background=background,
            answer_timing=timing,
            lifetimes=lifetimes,
        )
        serving = asyncio.create_task(voice.serve_page(MEETING, page))
        await asyncio.sleep(0)
        try:
            yield Rig(voice, page, bulbul, chat, recorded, serving, lifetimes, feed)
        finally:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)
            background.cancel_scope.cancel()


def asked(listener: SpeechListener, text: str, start: float, *, who: Participant = ASHA) -> None:
    """`who` says `text` from `start` s for a second, then pauses long enough to end a question."""
    at = T0 + timedelta(seconds=start)
    listener.hear(SpeakingBegan(MEETING, who, at))
    listener.hear(SpeechHeard(MEETING, who, text, "en-IN", at, at + timedelta(seconds=1), True))
    listener.hear(SpeakingPaused(MEETING, who, at + timedelta(seconds=1.7)))


async def test_a_meeting_with_voice_off_has_nothing_listening() -> None:
    async with rig(Answering(), voice_on=False) as r:
        assert await r.voice.listen(MEETING) is None


async def test_a_question_heard_is_answered_aloud_on_the_page_and_recorded() -> None:
    async with rig(Answering("Delivery is on the fifth.")) as r:
        asked(await r.listener(), "CoCall, when is delivery?", 0.0)
        await until(lambda: len(r.recorded) == 1)

    assert r.page.audio_by_segment[1] == pcm_for("Delivery is on the fifth.")
    assert "speaking" in r.page.states
    [answer] = r.recorded
    assert (answer.text, answer.by_agent) == ("Delivery is on the fifth.", True)


async def test_a_question_queued_too_long_is_answered_in_chat() -> None:
    timing = AnswerTiming(floor_gap_s=0.0, floor_wait_s=0.5, queue_max_s=0.05)
    async with rig(Answering("Slow.", delay_s=0.3), timing=timing) as r:
        listener = await r.listener()
        asked(listener, "CoCall, first?", 0.0)
        asked(listener, "CoCall, second?", 0.0, who=RAVI)
        await until(lambda: len(r.recorded) == 1 and len(r.chat.messages) == 1)

    assert r.chat.messages == [f"To Ravi: Slow. {ANSWERED_IN_CHAT_WHILE_BUSY}"]


async def test_muting_shows_on_the_tile_and_ignores_questions_until_unmuted() -> None:
    async with rig(Answering("Delivery is on the fifth.")) as r:
        await r.voice.mute(MEETING, True)
        assert (r.voice.state(MEETING), r.voice.is_muted(MEETING)) == (VoiceState.MUTED, True)
        asked(await r.listener(), "CoCall, when is delivery?", 0.0)
        await asyncio.sleep(0.1)
        assert r.bulbul.spoken == []

        await r.voice.mute(MEETING, False)

        assert (r.voice.state(MEETING), r.voice.is_muted(MEETING)) == (VoiceState.IDLE, False)


async def test_each_state_reaches_the_feed() -> None:
    async with rig(Answering()) as r, r.feed.subscribe(MEETING) as states:
        await r.voice.mute(MEETING, True)
        assert await anext(states) is VoiceState.MUTED


async def test_once_the_meeting_is_over_its_mute_and_tile_are_let_go() -> None:
    async with rig(Answering()) as r:
        await r.voice.mute(MEETING, True)
        await r.lifetimes.over(MEETING)

        assert (r.voice.state(MEETING), r.voice.is_muted(MEETING)) == (VoiceState.IDLE, False)


async def test_once_the_meeting_is_over_late_questions_and_a_ready_page_are_ignored() -> None:
    async with rig(Answering("Late.")) as r:
        listener = await r.listener()
        await r.lifetimes.over(MEETING)
        asked(listener, "CoCall, one more thing?", 0.0)
        r.page.report_ready()
        await asyncio.sleep(0.1)

    assert r.bulbul.spoken == []
    assert r.bulbul.warm == []
    assert r.bulbul.released == [MEETING]


async def test_the_test_tone_plays_only_through_a_connected_page() -> None:
    async with rig(Answering()) as r:
        assert await r.voice.play_test_tone(MEETING)
        assert not await r.voice.play_test_tone(uuid4())

    assert r.page.segments


async def test_a_wake_phrase_cannot_survive_a_mute() -> None:
    answering = Answering("Yes.")
    async with rig(answering) as r:
        listener = await r.listener()
        asked(listener, "CoCall", 0)
        await r.voice.mute(MEETING, True)
        asked(listener, "CoCall", 2)
        await r.voice.mute(MEETING, False)
        asked(listener, "Are we agreed?", 4)
        asked(listener, "CoCall, when?", 6)
        await until(lambda: bool(r.recorded))
    assert [request["question"] for request in answering.asked] == ["when?"]


def says(
    listener: SpeechListener,
    text: str,
    start: float,
    end: float,
    *,
    who: Participant = ASHA,
    opens: bool = True,
) -> None:
    begun, ended = T0 + timedelta(seconds=start), T0 + timedelta(seconds=end)
    listener.hear(SpeakingBegan(MEETING, who, begun))
    listener.hear(SpeechHeard(MEETING, who, text, "en-IN", begun, ended, opens))


def pauses(listener: SpeechListener, at: float, *, who: Participant = ASHA) -> None:
    listener.hear(SpeakingPaused(MEETING, who, T0 + timedelta(seconds=at)))


async def test_three_people_asking_at_once_are_each_answered_one_after_another() -> None:
    answering = Answering("Yes.", delay_s=0.05)
    async with rig(answering) as r:
        listener = await r.listener()
        questions = {"when is delivery?": ASHA, "who signs off?": RAVI, "is support free?": NEHA}
        for n, (question, who) in enumerate(questions.items()):
            says(listener, f"CoCall, {question}", 0.1 * n, 1 + 0.1 * n, who=who)
        for n, who in enumerate(questions.values()):
            pauses(listener, 1 + 0.1 * n, who=who)
        await until(lambda: len(r.recorded) == 3)

    assert {q["question"]: q["asked_by"] for q in answering.asked} == {
        question: who.name for question, who in questions.items()
    }


async def test_one_voice_in_two_microphones_is_answered_once() -> None:
    """Two laptops in one meeting room both pick the question up."""
    answering = Answering("On the fifth.")
    async with rig(answering) as r:
        listener = await r.listener()
        says(listener, "CoCall, when is the delivery?", 0, 1)
        says(listener, "Hey CoCall, when is delivery", 0.2, 1.1, who=RAVI)
        pauses(listener, 1)
        pauses(listener, 1.1, who=RAVI)
        await until(lambda: len(r.recorded) == 1)
        await asyncio.sleep(0.05)

    assert len(answering.asked) == 1


async def test_the_same_question_a_little_later_is_a_question_of_its_own() -> None:
    answering = Answering("On the fifth.")
    async with rig(answering) as r:
        listener = await r.listener()
        asked(listener, "CoCall, when is delivery?", 0)
        asked(listener, "CoCall, when is delivery?", 4, who=RAVI)
        await until(lambda: len(r.recorded) == 2)


async def test_a_question_that_goes_on_after_a_breath_is_answered_whole_and_once() -> None:
    answering = Answering("Forty lakh.", delay_s=0.05)
    async with rig(answering) as r:
        listener = await r.listener()
        says(listener, "CoCall, can you tell me.", 0, 1)
        pauses(listener, 1)
        await asyncio.sleep(0.01)
        says(listener, "what the Enterprise price is?", 2, 3, opens=False)
        pauses(listener, 3)
        await until(lambda: len(r.recorded) == 1)
        await asyncio.sleep(0.1)

    assert answering.asked[-1]["question"] == ("can you tell me. what the Enterprise price is?")
    assert len(r.recorded) == 1
    assert r.chat.messages == []


async def test_thanking_the_agent_on_asking_keeps_the_question() -> None:
    answering = Answering("Forty lakh.", delay_s=0.05)
    async with rig(answering) as r:
        listener = await r.listener()
        says(listener, "CoCall, what's the price?", 0, 1)
        pauses(listener, 1)
        await asyncio.sleep(0.01)
        says(listener, "Thank you.", 2, 2.5, opens=False)
        pauses(listener, 2.5)
        await until(lambda: len(r.recorded) == 1)

    assert [q["question"] for q in answering.asked] == ["what's the price?"]


async def test_never_mind_before_the_answer_is_heard_drops_it() -> None:
    async with rig(Answering("Forty lakh.", delay_s=0.1)) as r:
        listener = await r.listener()
        asked(listener, "CoCall, what's the price?", 0)
        await asyncio.sleep(0.02)
        asked(listener, "CoCall, never mind.", 4)
        await asyncio.sleep(0.2)
        assert r.voice.state(MEETING) is VoiceState.IDLE

    assert r.recorded == [] and r.page.segments == [] and r.chat.messages == []


async def test_one_person_falling_silent_leaves_the_agent_listening_to_another() -> None:
    async with rig(Answering()) as r:
        listener = await r.listener()
        for who in (ASHA, RAVI):
            says(listener, "Hey CoCall", 0, 1, who=who)
            pauses(listener, 1, who=who)
        await until(lambda: r.voice.state(MEETING) is VoiceState.LISTENING)
        listener.lost(ASHA)
        await asyncio.sleep(0.02)
        assert r.voice.state(MEETING) is VoiceState.LISTENING
        listener.lost(RAVI)
        await until(lambda: r.voice.state(MEETING) is VoiceState.IDLE)


async def test_noise_after_a_question_neither_holds_it_back_nor_silences_the_agent() -> None:
    """A fan by Asha's microphone never pauses, but it says nothing either."""
    async with rig(Answering("Forty lakh.")) as r:
        listener = await r.listener()
        says(listener, "CoCall, what's the price?", 0, 12)
        listener.hear(
            NoWordsHeard(MEETING, ASHA, T0 + timedelta(seconds=12), T0 + timedelta(seconds=24))
        )
        listener.hear(VoicedFor(MEETING, ASHA, T0, timedelta(seconds=1)))
        await until(lambda: len(r.recorded) == 1)

    assert r.recorded[0].text == "Forty lakh."
    assert "pause" not in [t["type"] for t in r.page.texts]


async def test_someone_speaking_up_over_their_own_noise_takes_the_floor_again() -> None:
    timing = AnswerTiming(floor_gap_s=0.0, floor_wait_s=0.1, queue_max_s=2.0)
    async with rig(Answering("Forty lakh."), timing=timing) as r:
        listener = await r.listener()
        listener.hear(SpeakingBegan(MEETING, RAVI, T0))
        listener.hear(NoWordsHeard(MEETING, RAVI, T0, T0 + timedelta(seconds=12)))
        listener.hear(
            SpeechHeard(
                MEETING, RAVI, "so I was saying", "en-IN", T0, T0 + timedelta(seconds=24), False
            )
        )
        asked(listener, "CoCall, what's the price?", 24)
        await until(lambda: r.chat.messages)

    assert r.recorded == []


class CannotGetReady(Answering):
    async def get_ready(self, meeting_id: MeetingId) -> None:
        raise RuntimeError("no model")


async def test_background_work_that_fails_leaves_the_rest_of_voice_running() -> None:
    async with rig(CannotGetReady("Delivery is on the fifth.")) as r:
        r.page.report_ready()
        await asyncio.sleep(0.05)
        asked(await r.listener(), "CoCall, when is delivery?", 0.0)
        await until(lambda: len(r.recorded) == 1)
