import logging
from datetime import UTC, datetime
from typing import Any

import anyio
import pytest

from app.bridge import ChatMessage
from app.core.chat import TOO_MANY_QUESTIONS
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes, Mute
from app.invocations import ChatInvocations, InvocationLimits, InvocationRates, question_in
from app.invocations.chat import COULDNT_ANSWER, HOW_TO_ASK, LOOKING_IT_UP
from app.transcript.model import MeetingId, Participant
from tests.answers.sources import INTERNAL_TEXT, SHAREABLE_TEXT, stored_meeting
from tests.answers.web_lookup import FROM_RBI, LOOKS_UP, two_passes, with_web
from tests.fakes.chat import FakeChat
from tests.fakes.tracing import RecordingTracer
from tests.fakes.web import RBI, FakeWeb
from tests.llm.scripted_model import Request, ScriptedModel, failing
from tests.waiting import until

BEN = Participant(key="200", name="Ben")
LIMITS = InvocationLimits(per_meeting_per_minute=6, per_sender_per_minute=3)


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("@CoCall what's the price?", "what's the price?"),
        ("  @cocall, kitna discount milega?", "kitna discount milega?"),
        ("@Co-Call: who's presenting?", "who's presenting?"),
        ("@CoCall", ""),
        ("what's the price? @CoCall", None),
        ("CoCall is transcribing this meeting for Asha", None),
        ("@CoCaller hi", None),
        ("@ CoCall what now?", "what now?"),
        ("@co call — budget?", "budget?"),
        ("@COCALL\nline two", "line two"),
        ("Hey @CoCall, what now?", "what now?"),
        ("hi@cocall.example wrote back", None),
        ("email me @CoCall", None),
        ("", None),
    ],
)
def test_only_messages_starting_with_the_mention_are_invocations(
    text: str, question: str | None
) -> None:
    assert question_in(text) == question


def said(text: str) -> ChatMessage:
    return ChatMessage(sender=BEN, text=text, sent_at=datetime(2026, 11, 20, tzinfo=UTC))


def answering(text: str) -> ScriptedModel:
    def script(_request: Request) -> dict[str, Any]:
        return {"answer": text, "found": True, "from_transcript": True, "passages": []}

    return ScriptedModel(script)


async def invoke(
    session_factory: SessionFactory, model: ScriptedModel, text: str, chat: FakeChat | None = None
) -> tuple[FakeChat, MeetingId]:
    chat = chat or FakeChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    await ChatInvocations(
        sources.answers(model), chat, LIMITS, lifetimes=MeetingLifetimes()
    ).handle(sources.meeting_id, said(text))
    return chat, sources.meeting_id


async def test_an_invocation_is_answered_in_chat_from_shareable_materials_only(
    session_factory: SessionFactory,
) -> None:
    model = answering("Enterprise is 40 lakh.")

    chat, meeting_id = await invoke(session_factory, model, "@CoCall price?")

    assert chat.posted == [(meeting_id, "Enterprise is 40 lakh.")]
    [request] = model.requests
    assert SHAREABLE_TEXT in request.prompt
    assert INTERNAL_TEXT not in request.prompt
    assert 'asked_by="Ben"' in request.prompt
    assert request.prompt.endswith("price?\n</question>")


async def test_an_answered_invocation_is_one_traced_operation_of_its_meeting(
    session_factory: SessionFactory, traced: RecordingTracer
) -> None:
    chat, meeting_id = await invoke(
        session_factory, answering("Enterprise is 40 lakh."), "@CoCall price?"
    )

    [operation] = [op for op in traced.operations if op.name == "answer-in-chat"]
    assert operation.meeting_id == meeting_id
    assert operation.input == "price?"
    assert operation.outputs == ["Enterprise is 40 lakh."]
    assert chat.posted == [(meeting_id, "Enterprise is 40 lakh.")]


async def test_other_chat_gets_no_reply_and_no_model_call(session_factory: SessionFactory) -> None:
    model = answering("unused")

    chat, _ = await invoke(session_factory, model, "Can everyone see my screen?")

    assert chat.posted == []
    assert model.requests == []


async def test_a_bare_mention_gets_told_how_to_ask_without_a_model_call(
    session_factory: SessionFactory,
) -> None:
    model = answering("unused")

    chat, meeting_id = await invoke(session_factory, model, "@CoCall  ")

    assert chat.posted == [(meeting_id, HOW_TO_ASK)]
    assert model.requests == []


async def test_a_model_failure_is_answered_with_an_apology(session_factory: SessionFactory) -> None:
    chat, meeting_id = await invoke(session_factory, ScriptedModel(failing), "@CoCall price?")

    assert chat.posted == [(meeting_id, COULDNT_ANSWER)]


async def test_any_other_failure_is_answered_with_an_apology_too(
    session_factory: SessionFactory,
) -> None:
    def broken(_request: Request) -> dict[str, Any]:
        raise RuntimeError("connection reset")

    chat, meeting_id = await invoke(session_factory, ScriptedModel(broken), "@CoCall price?")

    assert chat.posted == [(meeting_id, COULDNT_ANSWER)]


async def test_a_reply_that_cannot_be_posted_is_logged_not_raised(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    await invoke(session_factory, answering("40 lakh."), "@CoCall price?", FakeChat(fails=True))

    assert "Couldn't post an answer" in caplog.text


@pytest.mark.parametrize("reply", ["@CoCall says 40 lakh.", "@ @CoCall: 40 lakh", " @cocall 40"])
async def test_an_answer_never_invokes_the_agent_again(
    session_factory: SessionFactory, reply: str
) -> None:
    chat, _ = await invoke(session_factory, answering(reply), "@CoCall price?")

    [(_, posted)] = chat.posted
    assert question_in(posted) is None


async def test_invocations_past_a_senders_limit_are_ignored_without_a_model_call(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    model = answering("Enterprise is 40 lakh.")
    chat = FakeChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    one_each = InvocationLimits(
        per_meeting_per_minute=10, per_sender_per_minute=1, max_concurrent=2
    )
    invocations = ChatInvocations(
        sources.answers(model), chat, one_each, lifetimes=MeetingLifetimes()
    )

    await invocations.handle(sources.meeting_id, said("@CoCall price?"))
    await invocations.handle(sources.meeting_id, said("@CoCall price again?"))

    assert chat.messages == ["Enterprise is 40 lakh.", TOO_MANY_QUESTIONS]
    assert len(model.requests) == 1
    assert "one sender is flooding" in caplog.text
    assert "Ben" not in caplog.text


async def test_invocations_past_a_meetings_limit_are_ignored_whoever_sends_them(
    session_factory: SessionFactory,
) -> None:
    model = answering("Enterprise is 40 lakh.")
    chat = FakeChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    one = InvocationLimits(per_meeting_per_minute=1, per_sender_per_minute=5, max_concurrent=2)
    invocations = ChatInvocations(sources.answers(model), chat, one, lifetimes=MeetingLifetimes())
    other = ChatMessage(
        sender=Participant(key="300", name="Chen"),
        text="@CoCall discount?",
        sent_at=datetime(2026, 11, 20, tzinfo=UTC),
    )

    await invocations.handle(sources.meeting_id, said("@CoCall price?"))
    await invocations.handle(sources.meeting_id, other)
    await invocations.handle(sources.meeting_id, other)

    # Told once, not for every question past the limit.
    assert chat.messages == ["Enterprise is 40 lakh.", TOO_MANY_QUESTIONS]
    assert len(model.requests) == 1


async def test_questions_asked_at_once_wait_their_turn_and_each_answer_names_its_asker(
    session_factory: SessionFactory,
) -> None:
    release = anyio.Event()

    class SlowChat(FakeChat):
        async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None:
            await release.wait()
            await super().post_in_chat(meeting_id, message)

    chat, model = SlowChat(), answering("40 lakh.")
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    invocations = ChatInvocations(
        sources.answers(model), chat, LIMITS, lifetimes=MeetingLifetimes()
    )
    askers = [Participant("1", "Asha"), Participant("2", "Ravi"), Participant("3", "Neha")]

    async with anyio.create_task_group() as tasks:
        for asker in askers:
            message = ChatMessage(asker, "@CoCall price?", datetime(2026, 11, 20, tzinfo=UTC))
            tasks.start_soon(invocations.handle, sources.meeting_id, message)
        await until(lambda: len(model.requests) >= LIMITS.max_concurrent)
        await anyio.sleep(0.05)
        assert len(model.requests) == LIMITS.max_concurrent  # the third waits
        release.set()

    assert sorted(chat.messages) == [f"To {name}: 40 lakh." for name in ("Asha", "Neha", "Ravi")]


async def test_a_question_waiting_its_turn_when_chat_is_muted_is_dropped(
    session_factory: SessionFactory,
) -> None:
    release = anyio.Event()

    class SlowChat(FakeChat):
        async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None:
            await release.wait()
            await super().post_in_chat(meeting_id, message)

    chat = SlowChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    single = InvocationLimits(per_meeting_per_minute=10, per_sender_per_minute=10, max_concurrent=1)
    lifetimes = MeetingLifetimes()
    invocations = ChatInvocations(
        sources.answers(answering("40 lakh.")), chat, single, lifetimes=lifetimes
    )

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(invocations.handle, sources.meeting_id, said("@CoCall price?"))
        await anyio.sleep(0.1)
        tasks.start_soon(invocations.handle, sources.meeting_id, said("@CoCall and now?"))
        await anyio.sleep(0.05)
        lifetimes.mute(sources.meeting_id, Mute.CHAT, True)
        release.set()

    assert len(chat.posted) == 1


async def test_chat_and_spoken_invocations_share_one_limit_per_meeting(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    limits = InvocationLimits(per_meeting_per_minute=1, per_sender_per_minute=5, max_concurrent=2)
    rates = InvocationRates.of(limits)
    assert rates.per_meeting.try_acquire(sources.meeting_id)  # a spoken Invocation took it
    chat = FakeChat()
    model = answering("unused")

    await ChatInvocations(
        sources.answers(model), chat, limits, rates, lifetimes=MeetingLifetimes()
    ).handle(sources.meeting_id, said("@CoCall price?"))

    assert chat.messages == [TOO_MANY_QUESTIONS]
    assert model.requests == []


async def test_an_answer_that_searches_the_web_says_so_in_chat_first(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Let's talk loans.")
    model = two_passes(LOOKS_UP, FROM_RBI | {"answer": "It's 5.25 per cent, per the RBI."})
    chat = FakeChat()

    await ChatInvocations(
        with_web(sources, model, FakeWeb([RBI])), chat, LIMITS, lifetimes=MeetingLifetimes()
    ).handle(sources.meeting_id, said("@CoCall what's the repo rate?"))

    assert chat.posted == [
        (sources.meeting_id, LOOKING_IT_UP),
        (sources.meeting_id, "It's 5.25 per cent, per the RBI. (Web: rbi.org.in)"),
    ]


async def test_muted_chat_answers_ignore_invocations_until_unmuted(
    session_factory: SessionFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Security review F5: the host's team can silence chat answers mid-call."""
    caplog.set_level(logging.INFO)
    model = answering("Pricing is in the deck.")
    chat = FakeChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    lifetimes = MeetingLifetimes()
    invocations = ChatInvocations(sources.answers(model), chat, LIMITS, lifetimes=lifetimes)

    lifetimes.mute(sources.meeting_id, Mute.CHAT, True)
    await invocations.handle(sources.meeting_id, said("@CoCall price?"))

    assert invocations.is_muted(sources.meeting_id)
    assert chat.posted == [] and model.requests == []
    assert "chat answers are muted" in caplog.text

    lifetimes.mute(sources.meeting_id, Mute.CHAT, False)
    await invocations.handle(sources.meeting_id, said("@CoCall price?"))

    assert chat.messages == ["Pricing is in the deck."]


async def test_a_muted_invocation_spends_none_of_the_senders_limit(
    session_factory: SessionFactory,
) -> None:
    model = answering("Pricing is in the deck.")
    chat = FakeChat()
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    one_each = InvocationLimits(per_meeting_per_minute=10, per_sender_per_minute=1)
    lifetimes = MeetingLifetimes()
    invocations = ChatInvocations(sources.answers(model), chat, one_each, lifetimes=lifetimes)

    lifetimes.mute(sources.meeting_id, Mute.CHAT, True)
    await invocations.handle(sources.meeting_id, said("@CoCall price?"))
    lifetimes.mute(sources.meeting_id, Mute.CHAT, False)
    await invocations.handle(sources.meeting_id, said("@CoCall price?"))

    assert len(chat.posted) == 1


async def test_a_meeting_over_forgets_its_mute(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, "Hi.")
    lifetimes = MeetingLifetimes()
    invocations = ChatInvocations(
        sources.answers(answering("Hi")), FakeChat(), LIMITS, lifetimes=lifetimes
    )
    lifetimes.mute(sources.meeting_id, Mute.CHAT, True)

    await lifetimes.over(sources.meeting_id)

    assert not invocations.is_muted(sources.meeting_id)


async def test_an_answer_that_opens_by_naming_the_agent_is_not_a_new_invocation(
    session_factory: SessionFactory,
) -> None:
    model = answering("Hey @CoCall here: pricing is shared.")

    chat, _ = await invoke(session_factory, model, "@CoCall price?")

    [(_, posted)] = chat.posted
    assert question_in(posted) is None
