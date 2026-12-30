from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.db import MeetingGoneError, SessionFactory
from app.transcript.model import MeetingId, Participant, Utterance
from app.transcript.repository import TranscriptRepository
from tests.conftest import create_meeting

CALL_START = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
ASHA = Participant(key="100", name="Asha Rao")
BEN = Participant(key="200", name="Ben Cole")
COCALL = Participant(key="cocall-agent", name="CoCall")


async def _new_meeting(session_factory: SessionFactory) -> MeetingId:
    return (await create_meeting(session_factory)).id


def _utterance(
    meeting_id: MeetingId, participant: Participant, at_second: int, text: str
) -> Utterance:
    started_at = CALL_START + timedelta(seconds=at_second)
    return Utterance(
        meeting_id=meeting_id,
        participant=participant,
        started_at=started_at,
        ended_at=started_at + timedelta(seconds=2),
        text=text,
        language="hi-IN",
    )


async def test_stored_utterances_reproduce_the_conversation(
    session_factory: SessionFactory,
) -> None:
    meeting_id = await _new_meeting(session_factory)
    repository = TranscriptRepository(session_factory)
    spoken = [
        replace(
            _utterance(meeting_id, ASHA, 0, "हाँ, तो pricing पे बात करते हैं।"),
            code_mixed_text="Haan, to pricing pe baat karte hain.",
        ),
        _utterance(meeting_id, BEN, 3, "Sure, what's the per-seat number?"),
    ]

    for utterance in spoken:
        await repository.store(utterance)

    transcript = await repository.transcript(meeting_id)
    assert transcript.utterances == tuple(spoken)


async def test_the_agents_own_utterances_are_read_back_as_the_agents(
    session_factory: SessionFactory,
) -> None:
    meeting_id = await _new_meeting(session_factory)
    repository = TranscriptRepository(session_factory)
    question = _utterance(meeting_id, ASHA, 0, "Hey CoCall, what did we say about delivery?")
    answer = replace(_utterance(meeting_id, COCALL, 4, "Delivery is in two weeks."), by_agent=True)

    for utterance in (question, answer):
        await repository.store(utterance)

    transcript = await repository.transcript(meeting_id)
    assert transcript.utterances == (question, answer)
    assert [u.by_agent for u in transcript.utterances] == [False, True]


async def test_utterances_arriving_out_of_order_are_ordered_by_start_time(
    session_factory: SessionFactory,
) -> None:
    meeting_id = await _new_meeting(session_factory)
    repository = TranscriptRepository(session_factory)
    first = _utterance(meeting_id, ASHA, 0, "Can everyone hear me?")
    second = _utterance(meeting_id, BEN, 1, "Yes, loud and clear.")
    third = _utterance(meeting_id, ASHA, 5, "Great, let's start.")

    for utterance in (third, second, first):
        await repository.store(utterance)

    transcript = await repository.transcript(meeting_id)
    assert transcript.utterances == (first, second, third)


async def test_transcript_holds_only_its_own_meetings_utterances(
    session_factory: SessionFactory,
) -> None:
    repository = TranscriptRepository(session_factory)
    ours = await _new_meeting(session_factory)
    theirs = await _new_meeting(session_factory)
    our_utterance = _utterance(ours, ASHA, 0, "This is our call.")
    await repository.store(our_utterance)
    await repository.store(_utterance(theirs, ASHA, 0, "This is another call."))

    transcript = await repository.transcript(ours)
    assert transcript.utterances == (our_utterance,)


async def test_utterance_for_an_unknown_meeting_is_rejected(
    session_factory: SessionFactory,
) -> None:
    repository = TranscriptRepository(session_factory)

    with pytest.raises(MeetingGoneError):
        await repository.store(_utterance(uuid4(), ASHA, 0, "Hello?"))


async def test_storing_an_utterance_gives_it_the_id_it_is_read_back_with(
    session_factory: SessionFactory,
) -> None:
    meeting_id = await _new_meeting(session_factory)
    repository = TranscriptRepository(session_factory)

    first = await repository.store(_utterance(meeting_id, ASHA, 0, "Namaste."))
    second = await repository.store(_utterance(meeting_id, BEN, 3, "Hello."))

    transcript = await repository.transcript(meeting_id)
    assert first.id is not None
    assert second.id is not None
    assert first.id != second.id
    assert [u.id for u in transcript.utterances] == [first.id, second.id]
