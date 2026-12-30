"""Artifact requests made in the meeting are refused upfront with fixed wording (ticket 42)."""

from typing import Any
from uuid import UUID

import pytest

from app.answers.prompts import ARTIFACT_MARK
from app.answers.refusals import USE_THE_CARD, artifact_refusal
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes
from app.invocations import ChatInvocations, InvocationLimits
from app.materials import Audience
from tests.answers.sources import stored_meeting
from tests.answers.test_engine import spoken_text
from tests.fakes.chat import FakeChat
from tests.invocations.test_chat import said
from tests.llm.scripted_model import Request, ScriptedModel, ScriptedStream

REFUSAL = (
    "Sorry, I can't make documents, decks or spreadsheets from the meeting. "
    "Only Asha Rao's team can request those, from their CoCall panel."
)


def judging(*, artifact_request: bool, text: str = "On it.") -> ScriptedModel:
    def script(_request: Request) -> dict[str, Any]:
        return {
            "answer": text,
            "found": True,
            "from_transcript": False,
            "passages": [],
            "web_query": "",
            "web_results": [],
            "artifact_request": artifact_request,
        }

    return ScriptedModel(script)


async def asha(_meeting_id: UUID) -> str | None:
    return "Asha Rao"


async def nameless(_meeting_id: UUID) -> str | None:
    return None


async def broken(_meeting_id: UUID) -> str | None:
    raise RuntimeError("database gone")


@pytest.mark.parametrize(
    "question",
    ["make a deck of this call", "इस मीटिंग का एक डॉक्यूमेंट बना दो", "iska ek proposal doc bana do"],
)
async def test_an_artifact_request_in_chat_gets_the_fixed_refusal_naming_the_owners_team(
    session_factory: SessionFactory, question: str
) -> None:
    sources = await stored_meeting(session_factory, "Let's talk pricing.")
    model = judging(artifact_request=True, text="Sure, I'll write the ₹50 lakh deck now!")
    chat = FakeChat()

    await ChatInvocations(
        sources.answers(model, owner_name=asha),
        chat,
        InvocationLimits(per_meeting_per_minute=6, per_sender_per_minute=3),
        lifetimes=MeetingLifetimes(),
    ).handle(sources.meeting_id, said(f"@CoCall {question}"))

    assert chat.posted == [(sources.meeting_id, REFUSAL)]
    [request] = model.requests
    assert "`artifact_request` true" in request.system
    assert "Internal" not in REFUSAL


async def test_a_question_about_a_deck_shown_in_the_call_is_answered_normally(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "The deck shows three plans.")
    model = judging(artifact_request=False, text="It showed three plans, as Priya said.")

    answer = await sources.answers(model, owner_name=asha).answer(
        sources.meeting_id, "what was in the deck they showed?", Audience.MEETING, asked_by="Ben"
    )

    assert answer.text.startswith("It showed three plans")
    assert "not that: answer it" in model.requests[0].system


@pytest.mark.parametrize(
    ("owner_name", "team"), [(nameless, "the host's team"), (broken, "the host's team")]
)
async def test_an_owner_without_a_name_or_a_failed_lookup_is_the_host(
    session_factory: SessionFactory, owner_name: Any, team: str
) -> None:
    sources = await stored_meeting(session_factory, "Hi.", with_materials=False)

    answer = await sources.answers(judging(artifact_request=True), owner_name=owner_name).answer(
        sources.meeting_id, "make a doc", Audience.MEETING, asked_by="Ben"
    )

    assert f"Only {team} can request those" in answer.text
    assert not answer.found


async def test_the_same_request_in_the_panel_points_to_the_card(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Hi.", with_materials=False)

    answer = await sources.answers(judging(artifact_request=True), owner_name=asha).answer(
        sources.meeting_id, "write me a recap doc", Audience.PANEL, asked_by="Asha"
    )

    assert answer.text == USE_THE_CARD


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en-IN", REFUSAL),
        ("hi-IN", artifact_refusal("Asha Rao", "hi-IN")),
        (None, REFUSAL),
    ],
)
async def test_an_artifact_request_asked_aloud_gets_the_refusal_in_its_language(
    session_factory: SessionFactory, language: str | None, expected: str
) -> None:
    sources = await stored_meeting(session_factory, "Hello.", with_materials=False)
    # The mark split across deltas, as a stream may write it.
    voice = ScriptedStream("  [[arti", "fact]]", " and some more")

    text = await spoken_text(
        sources.answers(judging(artifact_request=False), voice_model=voice, owner_name=asha),
        sources.meeting_id,
        "Hey CoCall, make a doc of this",
        language,
    )

    assert text == expected
    [request] = voice.requests
    assert f"reply with exactly {ARTIFACT_MARK}" in request.system


async def test_a_spoken_reply_that_only_starts_like_the_mark_is_said_as_written(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Hello.", with_materials=False)
    voice = ScriptedStream("[[a", "lso]] fine. ", "We covered pricing.")

    text = await spoken_text(
        sources.answers(judging(artifact_request=False), voice_model=voice, owner_name=asha),
        sources.meeting_id,
        "what did we cover?",
    )

    assert "We covered pricing." in text
    assert "Sorry" not in text


def test_the_hindi_refusal_is_in_devanagari_and_names_the_owner() -> None:
    refusal = artifact_refusal("Asha Rao", "hi-IN")

    assert refusal.startswith("माफ़ कीजिए")
    assert "Asha Rao की टीम" in refusal
    assert artifact_refusal(None, "hi-IN").count("होस्ट की टीम") == 1
    assert artifact_refusal("Asha", "xx-YY") == artifact_refusal("Asha")
    assert artifact_refusal("Asha", "or-IN") == artifact_refusal("Asha", "od-IN")
