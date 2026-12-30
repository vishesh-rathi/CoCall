"""The Agent's name with no pause after it: called, or only mentioned?"""

import asyncio
from dataclasses import replace

import pytest

from app.core.lifetimes import MeetingLifetimes
from app.speech import SpeechListener
from app.voice import AddressJudge, VoiceListening
from app.voice.addressing import AddressLimits
from app.voice.wake import PerhapsAddressed, perhaps_addressed
from tests.answers.test_moderation import Judge
from tests.voice.test_listening import (
    MEETING,
    PER_SENDER,
    TIMING,
    Recorded,
    began,
    heard,
    paused,
    per_sender,
)


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("CoCall can you hear me", "can you hear me"),
        ("को कॉल तो ये बिल लोकसभा में पास हो गया था क्या?", "तो ये बिल लोकसभा में पास हो गया था क्या?"),
        ("कोकॉल फ़िलहाल मैं तुम्हें टेस्ट कर रहा हूँ।", "फ़िलहाल मैं तुम्हें टेस्ट कर रहा हूँ।"),
        ("कॉल, कैसे हो तुम?", "कैसे हो तुम?"),
        ("Theek hai. CoCall what's next", "what's next"),
    ],
)
def test_a_sentence_opening_with_the_name_may_speak_to_the_agent(text: str, question: str) -> None:
    found = perhaps_addressed(text)
    assert found is not None
    assert found.question == question


@pytest.mark.parametrize("text", ["We use CoCall for this", "Local market kaisa hai", "CoCall", ""])
def test_the_name_elsewhere_or_alone_does_not(text: str) -> None:
    assert perhaps_addressed(text) is None


def test_a_clipped_name_counts_only_where_someone_starts_to_speak() -> None:
    assert perhaps_addressed("call kaisa tha") == PerhapsAddressed("call ", "kaisa tha")
    assert perhaps_addressed("call kaisa tha", opens_utterance=False) is None
    assert perhaps_addressed("Theek hai. Call kar lena") is None


class Told:
    """Says whether each sentence speaks to the Agent, once let."""

    def __init__(self, *answers: bool, held: bool = False) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []
        self.let = asyncio.Event()
        if not held:
            self.let.set()

    async def __call__(self, sentence: str) -> bool:
        self.asked.append(sentence)
        await self.let.wait()
        return self.answers.pop(0)


async def listener(recorded: Recorded, told: Told) -> SpeechListener:
    voice = VoiceListening(
        voice_on=recorded.is_voice_on,
        per_sender=per_sender(),
        on_invocation=recorded.invocations.append,
        on_listening=recorded.listening.append,
        speaks_to_agent=told,
        timing=TIMING,
        lifetimes=MeetingLifetimes(),
    )
    meeting = await voice.listen(MEETING)
    assert meeting is not None
    return meeting


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_a_question_with_no_pause_after_the_name_is_asked_once_judged() -> None:
    recorded, told = Recorded(), Told(True)
    ears = await listener(recorded, told)

    ears.hear(began(0))
    ears.hear(heard("CoCall pricing kya", 0, 1.2))
    ears.hear(heard("bola tha", 1.8, 2.5, opens=False))
    assert told.asked == []
    ears.hear(paused(2.5))
    await settle()

    assert told.asked == ["CoCall pricing kya bola tha"]
    assert [i.question for i in recorded.invocations] == ["pricing kya bola tha"]


async def test_a_mention_of_the_agent_is_left_alone_and_so_is_what_follows() -> None:
    recorded, told = Recorded(), Told(False)
    ears = await listener(recorded, told)

    ears.hear(heard("CoCall is great", 0, 1.2))
    ears.hear(paused(1.2))
    await settle()
    ears.hear(heard("for our calls", 1.6, 2.2, opens=False))
    ears.hear(paused(2.2))
    await settle()

    assert recorded.invocations == []
    assert recorded.listening == []
    assert told.asked == ["CoCall is great"]


async def test_the_wake_phrase_proper_needs_no_judging() -> None:
    recorded, told = Recorded(), Told()
    ears = await listener(recorded, told)

    ears.hear(heard("CoCall, timeline?", 0, 1.2))
    ears.hear(paused(1.2))

    assert [i.question for i in recorded.invocations] == ["timeline?"]
    assert told.asked == []


async def test_the_wake_phrase_after_a_mention_starts_the_question_there() -> None:
    recorded, told = Recorded(), Told()
    ears = await listener(recorded, told)

    ears.hear(heard("CoCall is great.", 0, 1.2))
    ears.hear(heard("Hey CoCall, what's the price?", 1.7, 3, opens=False))
    ears.hear(paused(3))

    assert [i.question for i in recorded.invocations] == ["what's the price?"]
    assert told.asked == []


async def test_a_question_that_goes_on_while_judged_is_judged_whole_and_asked_once() -> None:
    recorded, told = Recorded(), Told(True, held=True)
    ears = await listener(recorded, told)

    ears.hear(heard("CoCall pricing", 0, 1))
    ears.hear(paused(1))
    await settle()
    ears.hear(heard("kya hai", 1.4, 2, opens=False))
    ears.hear(paused(2))
    told.let.set()
    await settle()

    assert told.asked == ["CoCall pricing", "CoCall pricing kya hai"]
    assert [i.question for i in recorded.invocations] == ["pricing kya hai"]


@pytest.mark.parametrize(("p", "calls"), [(0.9, True), (0.31, True), (0.1, False)])
async def test_the_judges_probability_decides(p: float, calls: bool) -> None:
    judge = Judge(p)
    assert await AddressJudge(judge).speaks_to_agent("CoCall pricing kya hai") is calls
    assert "CoCall pricing kya hai" in judge.states[0]


class Slow(Judge):
    async def probability(self, **_: str) -> float:
        await asyncio.sleep(10)
        return 1.0


@pytest.mark.parametrize("judge", [Judge(failing=True), Slow()])
@pytest.mark.parametrize(
    ("sentence", "calls"), [("CoCall can you hear me?", True), ("CoCall is great.", False)]
)
async def test_without_a_judgement_only_what_is_written_as_a_question_is_answered(
    judge: Judge, sentence: str, calls: bool, caplog: pytest.LogCaptureFixture
) -> None:
    limits = replace(AddressLimits(), wait_s=0.02)
    assert await AddressJudge(judge, limits).speaks_to_agent(sentence) is calls
    assert sentence not in caplog.text


async def test_a_judged_question_over_the_limit_stays_refused_as_it_goes_on() -> None:
    recorded, told = Recorded(), Told(True, True)
    ears = await listener(recorded, told)
    for n in range(PER_SENDER):
        ears.hear(heard(f"CoCall, sawaal {n}?", 2 * n, 2 * n + 1))
        ears.hear(paused(2 * n + 1))

    ears.hear(heard("CoCall pricing kya", 10, 11))
    ears.hear(paused(11))
    await settle()
    ears.hear(heard("bola tha", 11.8, 12.5, opens=False))
    ears.hear(paused(12.5))
    await settle()

    assert len(recorded.invocations) == PER_SENDER
