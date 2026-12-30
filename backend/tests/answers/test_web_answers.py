"""Answers that look a public fact up on the web (ADR 0016), and the checks on what they send."""

import asyncio
from collections.abc import Sequence

import pytest

from app.answers import DECLINED, Moderation
from app.answers.engine import Answers
from app.answers.prompts import SEARCH_MARK
from app.answers.web import WebLookup
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes
from app.core.web import Page, SearchResult
from app.materials import Audience
from app.privacy import private_safe_query, proper_nouns
from app.transcript.model import MeetingId
from tests.answers.sources import Sources, rewriting_to, stored_meeting
from tests.answers.test_moderation import Judge
from tests.answers.web_lookup import FROM_RBI, LIMITS, LOOKS_UP, two_passes, with_web
from tests.fakes.web import RBI, FakeWeb
from tests.llm.scripted_model import ScriptedStream


async def test_a_question_the_sources_cant_answer_is_looked_up_and_answered_from_the_web(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Rates matter for the loan.")
    model = two_passes(LOOKS_UP, FROM_RBI)
    web = FakeWeb([RBI], [Page("https://rbi.org.in/policy", "Repo rate: 5.25 per cent.", None)])
    told: list[str] = []

    async def searching() -> None:
        told.append("searching")

    answer = await with_web(sources, model, web).answer(
        sources.meeting_id,
        "What's the repo rate now?",
        Audience.PANEL,
        asked_by="Asha",
        on_searching=searching,
    )

    assert told == ["searching"]
    assert web.queries == ["RBI repo rate December 2026"]
    assert web.fetched == [["https://www.rbi.org.in/policy"]]
    first, second = model.requests
    assert "You may look up a public fact on the web" in first.system
    assert "<web_results" not in first.prompt
    assert '<web_result id="W1" site="Reserve Bank of India"' in second.prompt
    # The fetched page's text replaces the snippet.
    assert "Repo rate: 5.25 per cent." in second.prompt
    assert "You searched the web" in second.system
    assert answer.text == FROM_RBI["answer"]
    # Only results really given are kept: W7 was made up.
    assert [s.url for s in answer.web_sources] == ["https://www.rbi.org.in/policy"]
    assert answer.web_sources[0].domain == "rbi.org.in"


async def test_in_meeting_chat_a_web_answer_names_the_site_it_rests_on(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    model = two_passes(LOOKS_UP, FROM_RBI | {"answer": "The repo rate is 5.25 per cent."})

    answer = await with_web(sources, model, FakeWeb([RBI])).answer(
        sources.meeting_id, "Repo rate?", Audience.MEETING, asked_by="Ben"
    )

    assert answer.text == "The repo rate is 5.25 per cent. (Web: rbi.org.in)"


async def test_a_meeting_past_its_share_of_web_lookups_answers_without_searching(
    session_factory: SessionFactory,
) -> None:
    """The day's TinyFish allowance is shared by every meeting: one meeting asking for lookup
    after lookup must not spend it for all the others."""
    sources = await stored_meeting(session_factory, "Rates matter for the loan.")
    web = FakeWeb([RBI])
    model = two_passes(LOOKS_UP, FROM_RBI)

    answer = await with_web(sources, model, web, web_share=lambda _meeting_id: False).answer(
        sources.meeting_id, "What's the repo rate now?", Audience.PANEL, asked_by="Asha"
    )

    assert web.queries == []
    assert answer.text  # still answered, saying it couldn't look it up


async def test_without_web_checks_the_web_is_never_offered_or_searched(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    model = two_passes(LOOKS_UP, FROM_RBI)
    web = FakeWeb([RBI])

    await with_web(sources, model, web, allowed=False).answer(
        sources.meeting_id, "Repo rate?", Audience.PANEL, asked_by="Asha"
    )

    [request] = model.requests
    assert "look up a public fact" not in request.system
    assert web.queries == []


async def test_a_query_carrying_a_name_from_the_call_is_never_sent(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Our budget is 72 lakh.")
    model = two_passes(
        {"answer": "Let me check.", "web_query": "Priya Sharma company funding"}, FROM_RBI
    )
    web = FakeWeb([RBI])
    told: list[str] = []

    async def searching() -> None:
        told.append("searching")

    await with_web(sources, model, web).answer(
        sources.meeting_id,
        "Who funds them?",
        Audience.PANEL,
        asked_by="Asha",
        on_searching=searching,
    )

    assert web.queries == []
    assert told == []
    assert "A web search wasn't possible" in model.requests[1].prompt


async def test_a_query_carrying_the_client_named_for_the_meeting_is_never_sent(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Our budget is 72 lakh.")
    model = two_passes(
        {"answer": "Let me check.", "web_query": "acme logistics annual revenue"}, FROM_RBI
    )
    web = FakeWeb([RBI])

    await with_web(sources, model, web, client="Acme Logistics Pvt Ltd").answer(
        sources.meeting_id, "How big are they?", Audience.MEETING, asked_by="Asha"
    )

    assert web.queries == []
    assert "A web search wasn't possible" in model.requests[1].prompt


async def test_a_spoken_query_carrying_the_client_named_for_the_meeting_is_never_sent(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    voice = TwoStreams(
        [SEARCH_MARK + " Acme Logistics revenue]]"],
        ["I couldn't look that up."],
    )
    web = FakeWeb([RBI])
    answers = with_web(
        sources, two_passes(LOOKS_UP, FROM_RBI), web, client="Acme Logistics", voice_model=voice
    )

    reply = await answers.spoken(
        sources.meeting_id, "How big are they?", asked_by="Ben", language="en-IN", max_chars=400
    )
    _ = [delta async for delta in reply.text]

    assert web.queries == []
    assert "A web search wasn't possible" in voice.requests[1].prompt


async def test_a_failed_search_still_answers_saying_it_couldnt_confirm(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    model = two_passes(LOOKS_UP, FROM_RBI | {"web_results": []})

    answer = await with_web(sources, model, FakeWeb([RBI], down=True)).answer(
        sources.meeting_id, "Repo rate?", Audience.PANEL, asked_by="Asha"
    )

    assert "found nothing usable, or failed" in model.requests[1].prompt
    assert answer.web_sources == ()


async def test_slow_pages_leave_the_snippets(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    model = two_passes(LOOKS_UP, FROM_RBI)
    web = FakeWeb([RBI], slow_fetch=True)

    await with_web(sources, model, web).answer(
        sources.meeting_id, "Repo rate?", Audience.PANEL, asked_by="Asha"
    )

    assert RBI.snippet in model.requests[1].prompt


@pytest.mark.parametrize(
    ("query", "safe"),
    [
        ("RBI repo rate December 2026", True),
        ("Acme Corp annual revenue 2026", True),
        ("Priya pricing", False),  # a participant's name
        ("enterprise plan 72 lakh market price", False),  # a figure from the call
        ("enterprise plan 72.00 lakh market price", False),  # the same figure, written longer
        ("enterprise plan ७२ lakh market price", False),  # in Devanagari digits
        ("GST rate on 40 lakh software contract", True),  # the asker said 40 lakh themselves
        ("one two three four five six seven eight nine ten eleven twelve 13 14 15", False),
        ("   ", False),
        ("who owns +91 98765 43210", False),  # an identifier, restored from a placeholder
        ("rahul@acme.co.in company", False),
        ("support number [withheld]", False),
        ("support number <PHONE_1>", False),
    ],
)
def test_only_private_safe_queries_leave_the_app(query: str, safe: bool) -> None:
    kept = private_safe_query(
        query,
        question="What GST applies to a 40 lakh contract?",
        names=["Priya Sharma", "Asha"],
        private=["Our budget is 72 lakh.", "Margin floor 40 lakh"],
    )
    assert (kept is not None) is safe


def voice_answers(sources: Sources, voice: ScriptedStream, web: FakeWeb) -> Answers:
    async def web_allowed(_meeting_id: MeetingId) -> bool:
        return True

    return Answers(
        two_passes(LOOKS_UP, FROM_RBI),
        rewriting_to("unused"),
        sources.transcripts,
        sources.materials,
        voice_model=voice,
        web=WebLookup(web, LIMITS),
        web_allowed=web_allowed,
    )


class SlowlyDeclining(Judge):
    async def probability(self, **asked: str) -> float:
        await asyncio.sleep(0.5)
        self.states.append(asked["state"])
        return 0.99


class TwoStreams(ScriptedStream):
    """A spoken answer that asks to search, then answers from the results."""

    def __init__(self, first: Sequence[str], second: Sequence[str]) -> None:
        super().__init__()
        self.first, self.second = first, second

    async def stream(self, *, task: str, system: str, prompt: str, max_output_tokens: int):  # type: ignore[override]
        self.deltas = tuple(self.second if "<web_results" in prompt else self.first)
        async for delta in super().stream(
            task=task, system=system, prompt=prompt, max_output_tokens=max_output_tokens
        ):
            yield delta


async def test_a_spoken_answer_says_it_is_checking_online_then_answers_from_the_web(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    voice = TwoStreams(
        [SEARCH_MARK[:4], SEARCH_MARK[4:] + " RBI repo rate", " December 2026]]"],
        ["According to the RBI, the repo rate ", "is five point two five per cent."],
    )
    web = FakeWeb([RBI])
    told: list[str] = []

    async def searching() -> None:
        told.append("searching")

    reply = await voice_answers(sources, voice, web).spoken(
        sources.meeting_id,
        "What's the repo rate?",
        asked_by="Ben",
        language="en-IN",
        max_chars=400,
        on_searching=searching,
    )
    text = "".join([delta async for delta in reply.text])

    assert text == "According to the RBI, the repo rate is five point two five per cent."
    assert told == ["searching"]
    assert web.queries == ["RBI repo rate December 2026"]
    assert web.fetched == []  # Spoken answers read snippets: no time for pages.
    first, second = voice.requests
    assert SEARCH_MARK in first.system
    assert "You just searched the web" in second.system
    assert RBI.snippet in second.prompt


async def test_nothing_is_looked_up_for_a_spoken_question_the_judge_declines(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    voice = TwoStreams([f"{SEARCH_MARK} RBI repo rate]]"], ["unused"])
    web = FakeWeb([RBI])
    told: list[str] = []

    async def searching() -> None:
        told.append("searching")

    answers = Answers(
        two_passes(LOOKS_UP, FROM_RBI),
        rewriting_to("unused"),
        sources.transcripts,
        sources.materials,
        voice_model=voice,
        web=WebLookup(web, LIMITS),
        moderation=Moderation(SlowlyDeclining(), lifetimes=MeetingLifetimes()),
    )
    reply = await answers.spoken(
        sources.meeting_id,
        "Insult them",
        asked_by="Ben",
        language="en-IN",
        max_chars=400,
        on_searching=searching,
    )

    assert "".join([delta async for delta in reply.text]) == DECLINED
    assert web.queries == told == []


async def test_a_spoken_answer_that_doesnt_search_streams_as_written(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    voice = ScriptedStream("[Laughs] ", "Good question. ", "It depends.")

    reply = await voice_answers(sources, voice, FakeWeb([RBI])).spoken(
        sources.meeting_id, "Thoughts?", asked_by="Ben", language="en-IN", max_chars=400
    )

    assert "".join([d async for d in reply.text]) == "[Laughs] Good question. It depends."
    assert len(voice.requests) == 1


PRICING_SHEET = (
    "Pricing for the Zephyr rollout. Client: Halcyon Freight.\n"
    "Plan,Price,Notes\n"
    "Pro,49,the pricing floor\n"
    "Teams,99,as agreed with Halcyon"
)


def test_the_proper_nouns_of_materials_are_names_written_capitalised_mid_sentence() -> None:
    assert proper_nouns([PRICING_SHEET]) == {"zephyr", "freight", "halcyon"}


@pytest.mark.parametrize(
    ("query", "question", "safe"),
    [
        ("Halcyon Freight annual revenue", "Who is this client?", False),
        ("Zephyr rollout cost benchmark", "What does a rollout like this cost?", False),
        ("pricing for logistics SaaS", "What do logistics tools charge?", True),
        ("SaaS price per seat notes", "What do others charge?", True),
        ("Halcyon Freight annual revenue", "How big is Halcyon Freight?", True),
    ],
)
def test_a_query_may_not_carry_a_proper_noun_of_the_materials_the_asker_didnt_say(
    query: str, question: str, safe: bool
) -> None:
    kept = private_safe_query(
        query, question=question, names=[], private=[], materials=[PRICING_SHEET]
    )
    assert (kept is not None) is safe


@pytest.mark.parametrize(
    ("query", "safe"),
    [
        ("RBI repo rate 2026", True),
        ("RBI repo rate December 2026", True),
        ("India GST rate software", True),
        ("Zephyr repo rate 2026", False),
        ("Halcyon GST India", False),
        ("software price 2000 seats", False),  # a round figure from the call, no recent year
        ("software price ₹2025", False),
        ("software price 2025 lakh", False),
        ("software price 72 lakh 2026", False),
    ],
)
def test_a_query_may_name_the_year_and_the_public_authority_the_call_also_named(
    query: str, safe: bool
) -> None:
    kept = private_safe_query(
        query,
        question="अभी रेपो रेट क्या है?",
        names=["Priya Sharma"],
        private=["We go live in March 2026 with 2000 seats, 72 lakh, 2025 of them paid."],
        materials=[
            "Support from the Zephyr team in India starts in December. All prices exclude GST. "
            "The RBI rules apply. Our client Halcyon agreed."
        ],
    )
    assert (kept is not None) is safe


async def test_a_spoken_answer_reads_a_web_pages_yearless_date_as_chat_does(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Rates matter.", with_materials=False)
    dated = SearchResult(
        "Policy", "The new rate applies from 5 December.", RBI.url, "rbi.org.in", None
    )
    voice = TwoStreams(
        [f"{SEARCH_MARK} RBI repo rate]]"],
        ["The RBI has confirmed it applies from 5 December 2026."],
    )

    reply = await voice_answers(sources, voice, FakeWeb([dated])).spoken(
        sources.meeting_id, "When?", asked_by="Ben", language="en-IN", max_chars=400
    )

    assert "".join([d async for d in reply.text]) == (
        "The RBI has confirmed it applies from 5 December 2026."
    )
