import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.transcript.live import Live, SubscriberFellBehindError
from app.transcript.model import MeetingId, Participant, Utterance

pytestmark = pytest.mark.timeout(2)
"""A broken `Live` leaves a subscriber waiting forever: fail fast instead of at the suite's 60 s."""

ASHA = Participant(key="100", name="Asha Rao")
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _utterance(meeting_id: MeetingId, text: str, utterance_id: int = 1) -> Utterance:
    return Utterance(meeting_id, ASHA, AT, AT, text, "en-IN", id=utterance_id)


async def test_a_subscriber_receives_its_meetings_items_in_order() -> None:
    live = Live[Utterance]()
    ours, theirs = uuid4(), uuid4()

    async with live.subscribe(ours) as utterances:
        live.publish(ours, _utterance(ours, "first", 1))
        live.publish(theirs, _utterance(theirs, "not ours", 2))
        live.publish(ours, _utterance(ours, "second", 3))

        received = [(await anext(utterances)).text, (await anext(utterances)).text]

    assert received == ["first", "second"]


async def test_every_subscriber_to_a_meeting_receives_each_item() -> None:
    live = Live[Utterance]()
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as owner, live.subscribe(meeting_id) as delegate:
        live.publish(meeting_id, _utterance(meeting_id, "hello"))

        assert (await anext(owner)).text == "hello"
        assert (await anext(delegate)).text == "hello"


async def test_a_subscriber_gets_only_what_is_published_after_it_subscribed() -> None:
    live = Live[Utterance]()
    meeting_id = uuid4()
    live.publish(meeting_id, _utterance(meeting_id, "before anyone listened", 1))
    async with live.subscribe(meeting_id):
        pass
    live.publish(meeting_id, _utterance(meeting_id, "after the first one left", 2))

    async with live.subscribe(meeting_id) as utterances:
        live.publish(meeting_id, _utterance(meeting_id, "now", 3))

        assert (await anext(utterances)).text == "now"


async def test_a_subscriber_that_left_receives_nothing_more() -> None:
    live = Live[Utterance]()
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as stays:
        async with live.subscribe(meeting_id) as leaves:
            pass
        live.publish(meeting_id, _utterance(meeting_id, "after leaving"))

        assert (await anext(stays)).text == "after leaving"
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(anext(leaves), timeout=0.05)


async def test_a_subscriber_that_falls_behind_is_told_after_what_it_had_queued() -> None:
    live = Live[Utterance](max_queued=2)
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as utterances:
        for n in range(3):
            live.publish(meeting_id, _utterance(meeting_id, f"u{n}", n))

        assert (await anext(utterances)).text == "u0"
        assert (await anext(utterances)).text == "u1"
        with pytest.raises(SubscriberFellBehindError):
            await anext(utterances)


async def test_one_subscriber_falling_behind_does_not_affect_another() -> None:
    live = Live[Utterance](max_queued=1)
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as slow, live.subscribe(meeting_id) as fast:
        live.publish(meeting_id, _utterance(meeting_id, "u0", 0))
        assert (await anext(fast)).text == "u0"
        live.publish(meeting_id, _utterance(meeting_id, "u1", 1))

        assert (await anext(fast)).text == "u1"
        assert (await anext(slow)).text == "u0"
        with pytest.raises(SubscriberFellBehindError):
            await anext(slow)


async def test_a_gap_is_reported_before_delivering_anything_after_it() -> None:
    live = Live[int](max_queued=2)
    meeting = uuid4()
    async with live.subscribe(meeting) as events:
        for item in range(3):
            live.publish(meeting, item)
        assert await anext(events) == 0
        live.publish(meeting, 3)
        assert await anext(events) == 1
        with pytest.raises(SubscriberFellBehindError):
            await anext(events)
