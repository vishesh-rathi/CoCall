from datetime import UTC, datetime
from uuid import uuid4

import pytest

from cocall.transcript.live import LiveTranscripts, SubscriberFellBehindError
from cocall.transcript.model import MeetingId, Participant, Utterance

ASHA = Participant(key="100", name="Asha Rao")
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def _utterance(meeting_id: MeetingId, text: str, utterance_id: int = 1) -> Utterance:
    return Utterance(meeting_id, ASHA, AT, AT, text, "en-IN", id=utterance_id)


async def test_a_subscriber_receives_its_meetings_utterances_in_order() -> None:
    live = LiveTranscripts()
    ours, theirs = uuid4(), uuid4()

    async with live.subscribe(ours) as utterances:
        await live.accept(_utterance(ours, "first", 1))
        await live.accept(_utterance(theirs, "not ours", 2))
        await live.accept(_utterance(ours, "second", 3))

        received = [(await anext(utterances)).text, (await anext(utterances)).text]

    assert received == ["first", "second"]


async def test_every_subscriber_to_a_meeting_receives_each_utterance() -> None:
    live = LiveTranscripts()
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as owner, live.subscribe(meeting_id) as delegate:
        await live.accept(_utterance(meeting_id, "hello"))

        assert (await anext(owner)).text == "hello"
        assert (await anext(delegate)).text == "hello"


async def test_publishing_without_subscribers_is_harmless() -> None:
    live = LiveTranscripts()
    meeting_id = uuid4()
    async with live.subscribe(meeting_id):
        pass

    await live.accept(_utterance(meeting_id, "nobody is listening"))


async def test_a_subscriber_that_falls_behind_is_told_after_what_it_had_queued() -> None:
    live = LiveTranscripts(max_queued=2)
    meeting_id = uuid4()

    async with live.subscribe(meeting_id) as utterances:
        for n in range(3):
            await live.accept(_utterance(meeting_id, f"u{n}", n))

        assert (await anext(utterances)).text == "u0"
        assert (await anext(utterances)).text == "u1"
        with pytest.raises(SubscriberFellBehindError):
            await anext(utterances)
