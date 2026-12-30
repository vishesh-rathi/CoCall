"""Writes for a meeting: a missing meeting reads as gone; any other broken reference is a bug and
is left to surface as one."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import MeetingGoneError, SessionFactory, writing_for_meeting
from app.meetings import MeetingRepository
from tests.conftest import create_meeting


async def test_a_write_for_a_meeting_that_is_gone_reads_as_gone(
    session_factory: SessionFactory,
) -> None:
    gone = uuid4()

    with pytest.raises(MeetingGoneError):
        async with writing_for_meeting(session_factory, gone) as session:
            await session.execute(
                text("INSERT INTO participants (meeting_id, key, name) VALUES (:m, 'k', 'Asha')"),
                {"m": gone},
            )


async def test_another_broken_reference_is_not_mistaken_for_a_meeting_gone(
    session_factory: SessionFactory,
) -> None:
    """A Verdict on an Utterance that doesn't exist, in a meeting that does, is our own bug:
    reported as a deleted meeting (a 404) it would be hidden."""
    meeting = await create_meeting(session_factory)

    with pytest.raises(IntegrityError):
        async with writing_for_meeting(session_factory, meeting.id) as session:
            await session.execute(
                text(
                    "INSERT INTO verdicts (meeting_id, utterance_id, claim, outcome, findings)"
                    " VALUES (:m, 999999999, 'x', 'supported', '[]')"
                ),
                {"m": meeting.id},
            )


async def test_a_delegate_added_to_a_meeting_deleted_meanwhile_reads_as_gone(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    repository = MeetingRepository(session_factory)
    await repository.delete(meeting.id)

    with pytest.raises(MeetingGoneError):
        await repository.add_delegate(meeting.id, "ravi@example.com")
