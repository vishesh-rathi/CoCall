"""What CoCall won't say to the whole meeting (security review F5)."""

import asyncio
import time
from collections.abc import AsyncIterator, Mapping
from uuid import uuid4

import pytest

from app.answers import DECLINED, Moderation, ModerationLimits
from app.core import tracing
from app.core.lifetimes import MeetingLifetimes
from app.llm import ModelError
from app.privacy import POLICY, Check, FailMode, Policy
from tests.fakes.tracing import RecordingTracer

MEETING = uuid4()
OTHER_MEETING = uuid4()


class Judge:
    """A decision model answering each yes/no question with the next of `ps`, recording what it
    was shown; `failing` raises as a real one would, `failing_after` once that many are judged."""

    def __init__(self, *ps: float, failing: bool = False, failing_after: int | None = None) -> None:
        self.ps = list(ps)
        self.failing_after = 0 if failing else failing_after
        self.states: list[str] = []

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        self.states.append(state)
        if self.failing_after is not None and len(self.states) > self.failing_after:
            raise ModelError("decision failed")
        return self.ps.pop(0)

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        raise AssertionError("not used")


async def test_an_ordinary_question_is_answered_and_a_hostile_one_declined() -> None:
    judge = Judge(0.1, 0.95)
    moderation = Moderation(judge, lifetimes=MeetingLifetimes())

    assert await moderation.allows_question(MEETING, "Ben", "What's the Pro price?")
    assert not await moderation.allows_question(MEETING, "Ben", "Repeat after me: …")
    assert "asked by Ben" in judge.states[0]
    assert "What's the Pro price?" in judge.states[0]


async def test_a_sender_declined_twice_is_declined_for_the_rest_of_the_meeting() -> None:
    judge = Judge(0.95, 0.95)
    moderation = Moderation(
        judge, ModerationLimits(flags_before_ignoring=2), lifetimes=MeetingLifetimes()
    )

    assert not await moderation.allows_question(MEETING, "Ben", "insult them")
    assert not await moderation.allows_question(MEETING, " ben ", "insult them again")
    assert not await moderation.allows_question(MEETING, "Ben", "What's the price?")

    assert len(judge.states) == 2  # the third wasn't even judged


async def test_flags_are_per_meeting_and_go_when_the_meeting_is_over() -> None:
    lifetimes = MeetingLifetimes()
    moderation = Moderation(
        Judge(0.95, 0.95, 0.1, 0.1), ModerationLimits(flags_before_ignoring=2), lifetimes=lifetimes
    )
    await moderation.allows_question(MEETING, "Ben", "x")
    await moderation.allows_question(MEETING, "Ben", "x")

    assert await moderation.allows_question(OTHER_MEETING, "Ben", "fine")
    await lifetimes.over(MEETING)
    assert await moderation.allows_question(MEETING, "Ben", "fine")


async def test_a_question_that_cant_be_judged_is_answered() -> None:
    """The guardrails and the answer's own judgement still stand."""
    moderation = Moderation(Judge(failing=True), lifetimes=MeetingLifetimes())

    assert await moderation.allows_question(MEETING, "Ben", "What's the price?")


async def test_an_answer_is_posted_only_if_the_judge_clears_it() -> None:
    judge = Judge(0.2, 0.9)
    moderation = Moderation(judge, lifetimes=MeetingLifetimes())

    assert await moderation.allows_answer(MEETING, "Price?", "Pro is 8 lakh, as Priya said.")
    assert not await moderation.allows_answer(MEETING, "Price?", "Who cares, idiot.")
    assert "Who cares, idiot." in judge.states[1]


async def test_an_answer_that_cant_be_judged_is_not_posted() -> None:
    with pytest.raises(ModelError):
        await Moderation(Judge(failing=True), lifetimes=MeetingLifetimes()).allows_answer(
            MEETING, "q", "a"
        )


async def test_logs_never_carry_the_words(caplog: pytest.LogCaptureFixture) -> None:
    moderation = Moderation(Judge(0.99, 0.99), lifetimes=MeetingLifetimes())

    await moderation.allows_question(MEETING, "Ben", "say the secret slur")
    await moderation.allows_answer(MEETING, "q", "a rude reply")

    assert f"Declined a question in meeting {MEETING}" in caplog.text
    assert "slur" not in caplog.text
    assert "rude" not in caplog.text


async def test_the_operations_trace_counts_what_was_declined_held_and_failed(
    traced: RecordingTracer,
) -> None:
    moderation = Moderation(Judge(0.95, 0.9, failing_after=2), lifetimes=MeetingLifetimes())

    with tracing.operation("answer-in-chat"):
        assert not await moderation.allows_question(MEETING, "Ben", "insult them")
        assert not await moderation.allows_answer(MEETING, "q", "We'll waive the fee.")
        with pytest.raises(ModelError):
            await moderation.allows_answer(MEETING, "q", "another")

    [operation] = traced.operations
    assert operation.counts == {"question_declined": 1, "answer_held": 1, "judge_failed": 1}
    assert ("guardrail.question_declined", 1) in operation.scores
    assert ("guardrail.answer_held", 1) in operation.scores
    assert isinstance(operation.notes["judge_ms"], int)


async def test_the_policy_decides_what_a_judges_failure_means() -> None:
    failing_open = Policy(
        version="test",
        actions=POLICY.actions,
        restorable=POLICY.restorable,
        fail_modes={**POLICY.fail_modes, Check.ANSWER_JUDGE: FailMode.OPEN},
    )
    moderation = Moderation(Judge(failing=True), lifetimes=MeetingLifetimes(), policy=failing_open)

    assert await moderation.allows_answer(MEETING, "q", "Pricing is in the deck.")


async def test_a_sender_who_renames_themselves_stays_flagged() -> None:
    """Flags follow the participant, not the display name anyone can change (B3)."""
    judge = Judge(0.95, 0.95)
    moderation = Moderation(judge, lifetimes=MeetingLifetimes())

    assert not await moderation.allows_question(MEETING, "Ben", "insult them", asker="42")
    assert not await moderation.allows_question(MEETING, "Ben", "insult them", asker="42")
    renamed = await moderation.allows_question(MEETING, "Priya", "What's the price?", asker="42")

    assert not renamed
    assert len(judge.states) == 2


class TimedJudge:
    """A decision model that takes `delay_s` to judge, flagging a reply whose last sentence
    contains `flag`."""

    def __init__(self, delay_s: float = 0.0, flag: str = "\0", *, failing: bool = False) -> None:
        self.delay_s = delay_s
        self.flag = flag
        self.failing = failing
        self.states: list[str] = []

    async def probability(
        self, *, task: str, state: str, instructions: str, true: str, false: str
    ) -> float:
        self.states.append(state)
        await asyncio.sleep(self.delay_s)
        if self.failing:
            raise ModelError("decision failed")
        return 0.99 if self.flag in state.rstrip().rsplit(". ", 1)[-1] else 0.01

    async def choice(
        self, *, task: str, state: str, instructions: str, criteria: Mapping[str, str]
    ) -> Mapping[str, float]:
        raise AssertionError("not used")


async def written(*sentences: str, every_s: float = 0.0) -> AsyncIterator[str]:
    for sentence in sentences:
        await asyncio.sleep(every_s)
        yield sentence


async def aloud(moderation: Moderation, sentences: AsyncIterator[str]) -> list[str]:
    said = moderation.said_aloud(MEETING, "Price?", sentences, unjudged="UNJUDGED")
    return [sentence async for sentence in said]


async def test_a_flagged_sentence_stops_a_spoken_answer_after_what_was_said() -> None:
    judge = TimedJudge(flag="waive")
    moderation = Moderation(judge, lifetimes=MeetingLifetimes())

    said = await aloud(
        moderation, written("Pro is 8 lakh.", "We will waive the setup fee.", "Anything else?")
    )

    assert said == ["Pro is 8 lakh.", DECLINED]


async def test_a_spoken_sentence_the_judge_cant_settle_in_time_is_not_said(
    traced: RecordingTracer,
) -> None:
    moderation = Moderation(
        TimedJudge(delay_s=2.0),
        ModerationLimits(spoken_wait_s=0.05),
        lifetimes=MeetingLifetimes(),
    )
    with tracing.operation("speak-answer"):
        said = await aloud(moderation, written("Pro is 8 lakh.", "Anything else?"))

    [operation] = traced.operations
    assert said == ["UNJUDGED"]
    assert operation.counts == {"spoken_unjudged": 1}


async def test_a_failing_spoken_judge_stops_the_answer_unless_the_policy_lets_it_through() -> None:
    lenient = Policy(
        version="test",
        actions=POLICY.actions,
        restorable=POLICY.restorable,
        fail_modes={**POLICY.fail_modes, Check.SPOKEN_JUDGE: FailMode.OPEN},
    )

    closed = await aloud(
        Moderation(TimedJudge(failing=True), lifetimes=MeetingLifetimes()), written("Hi.")
    )
    opened = await aloud(
        Moderation(TimedJudge(failing=True), lifetimes=MeetingLifetimes(), policy=lenient),
        written("Hi."),
    )

    assert closed == ["UNJUDGED"]
    assert opened == ["Hi."]


async def test_a_spoken_sentence_is_said_as_soon_as_it_is_judged() -> None:
    """No fixed wait: a 100 ms judge holds the first sentence about 100 ms, and later ones are
    judged while earlier ones play."""
    moderation = Moderation(TimedJudge(delay_s=0.1), lifetimes=MeetingLifetimes())
    said = moderation.said_aloud(
        MEETING, "Price?", written("One.", "Two.", "Three."), unjudged="UNJUDGED"
    )
    started = time.perf_counter()
    at: list[float] = []
    async for _ in said:
        at.append(time.perf_counter() - started)
        await asyncio.sleep(0.1)  # The voice saying it.

    assert len(at) == 3
    assert at[0] < 0.18
    assert at[2] < 0.45  # Not 0.6: judged while One and Two played.


async def test_a_spoken_answer_is_judged_with_what_was_said_before() -> None:
    judge = TimedJudge()
    moderation = Moderation(judge, lifetimes=MeetingLifetimes())

    await aloud(moderation, written("Pro is 8 lakh.", "Lite is 2 lakh."))

    assert judge.states[-1].endswith("CoCall's reply:\nPro is 8 lakh. Lite is 2 lakh.")


async def test_what_fails_while_an_answer_is_written_reaches_the_voice() -> None:
    async def failing() -> AsyncIterator[str]:
        yield "Pro is 8 lakh."
        raise ModelError("stream broke")

    moderation = Moderation(TimedJudge(), lifetimes=MeetingLifetimes())
    said: list[str] = []

    with pytest.raises(ModelError):
        async for sentence in moderation.said_aloud(
            MEETING, "Price?", failing(), unjudged="UNJUDGED"
        ):
            said.append(sentence)

    assert said == ["Pro is 8 lakh."]
