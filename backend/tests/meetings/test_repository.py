from uuid import uuid4

from cocall.accounts import UserRepository
from cocall.db import SessionFactory
from cocall.meetings.model import MeetingStatus, Platform
from cocall.meetings.repository import MeetingRepository
from tests.conftest import create_meeting


async def test_a_created_meeting_can_be_read_back(session_factory: SessionFactory) -> None:
    created = await create_meeting(
        session_factory, platform=Platform.ZOOM, url="https://zoom.us/j/123456789"
    )

    meeting = await MeetingRepository(session_factory).get(created.id)

    assert meeting == created
    assert meeting is not None
    assert meeting.platform == Platform.ZOOM
    assert meeting.url == "https://zoom.us/j/123456789"
    assert meeting.status == MeetingStatus.CREATED
    assert meeting.recall_bot_id is None
    assert (meeting.started_at, meeting.ended_at) == (None, None)


async def test_an_unknown_meeting_reads_as_none(session_factory: SessionFactory) -> None:
    assert await MeetingRepository(session_factory).get(uuid4()) is None


async def test_a_delegate_is_stored_by_lowercased_email(session_factory: SessionFactory) -> None:
    repository = MeetingRepository(session_factory)
    meeting = await create_meeting(session_factory)

    await repository.add_delegate(meeting.id, " Ravi@Example.com ")
    await repository.add_delegate(meeting.id, "ravi@example.com")

    stored = await repository.get(meeting.id)
    assert stored is not None
    assert stored.delegate_emails == frozenset({"ravi@example.com"})


async def test_a_removed_delegate_is_gone(session_factory: SessionFactory) -> None:
    repository = MeetingRepository(session_factory)
    meeting = await create_meeting(session_factory)
    await repository.add_delegate(meeting.id, "ravi@example.com")
    await repository.add_delegate(meeting.id, "meera@example.com")

    updated = await repository.remove_delegate(meeting.id, "RAVI@example.com")

    assert updated.delegate_emails == frozenset({"meera@example.com"})


async def test_meetings_involving_a_user_include_those_they_are_a_delegate_of(
    session_factory: SessionFactory,
) -> None:
    repository = MeetingRepository(session_factory)
    delegate = await UserRepository(session_factory).sign_in(
        email=f"{uuid4().hex[:12]}@example.com", name="Ravi"
    )
    shared = await create_meeting(session_factory)
    await create_meeting(session_factory)
    await repository.add_delegate(shared.id, delegate.email.upper())

    involving = await repository.involving(delegate)

    assert [m.id for m in involving] == [shared.id]
    assert involving[0].delegate_emails == frozenset({delegate.email})
