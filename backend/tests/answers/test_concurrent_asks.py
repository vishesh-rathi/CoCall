"""A second Panel can ask or clear while the first is waiting for the model."""

import asyncio
from unittest.mock import AsyncMock

import anyio
import pytest

from app.answers import Answer, AskRepository, Asks, ConversationClearedError, Exchange
from app.core.db import SessionFactory
from tests.answers.sources import stored_meeting
from tests.fakes.accounts import signed_in
from tests.llm.scripted_model import NO_KEYTERMS


@pytest.mark.parametrize("clear", [False, True])
async def test_a_follow_up_sees_the_last_answer_unless_cleared_while_in_flight(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, clear: bool
) -> None:
    sources = await stored_meeting(session_factory, with_materials=False)
    meeting = sources.meeting_id
    owner = await signed_in(session_factory, email="a@example.com", name="Asha")
    started, resume = asyncio.Event(), asyncio.Event()

    async def reply(*args: object, **kwargs: object) -> Answer:
        if not started.is_set():
            started.set()
            await resume.wait()
            return Answer("40 lakh", True)
        return Answer("30 lakh", True)

    answers = sources.answers(NO_KEYTERMS)
    answer = AsyncMock(side_effect=reply)
    monkeypatch.setattr(answers, "answer", answer)
    asks = Asks(answers, AskRepository(session_factory), per_minute=10, per_hour=30)

    first = asyncio.create_task(asks.ask(meeting, owner.id, "Price?", asked_by="Asha"))
    await asyncio.wait_for(started.wait(), 3)
    if clear:
        await asyncio.wait_for(asks.clear(meeting, owner.id), 3)
    second = asyncio.create_task(asks.ask(meeting, owner.id, "And Pro?", asked_by="Asha"))
    await anyio.wait_all_tasks_blocked()
    resume.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    turns = await asks.conversation(meeting, owner.id)
    assert [t.question for t in turns] == (["And Pro?"] if clear else ["Price?", "And Pro?"])
    assert answer.await_args_list[1].kwargs["history"] == (
        [] if clear else [Exchange("Price?", "40 lakh")]
    )
    if clear:
        assert isinstance(results[0], ConversationClearedError)
    else:
        assert results[0] == turns[0]
    assert results[1] == turns[-1]
