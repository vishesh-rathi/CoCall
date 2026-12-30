import secrets
from uuid import uuid4

from sqlalchemy import text

from app.core.db import SessionFactory
from app.meetings.model import MeetingStatus, Platform
from app.meetings.repository import MeetingRepository
from tests.conftest import create_meeting
from tests.fakes.accounts import signed_in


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
    assert meeting.bot_id is None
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
    delegate = await signed_in(
        session_factory, email=f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com", name="Ravi"
    )
    shared = await create_meeting(session_factory)
    await create_meeting(session_factory)
    await repository.add_delegate(shared.id, delegate.email.upper())

    involving = await repository.involving(delegate)

    assert [m.id for m in involving] == [shared.id]
    assert involving[0].delegate_emails == frozenset({delegate.email})


async def test_only_a_hash_of_the_ingest_and_voice_tokens_is_stored(
    session_factory: SessionFactory,
) -> None:
    owner = await signed_in(
        session_factory, email=f"{uuid4().hex[:12]}@{uuid4().hex[:12]}.example.com", name="Asha"
    )
    meetings = MeetingRepository(session_factory)
    ingest_token, voice_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    created = await meetings.create(
        owner_id=owner.id,
        platform=Platform.GOOGLE_MEET,
        url="https://meet.google.com/abc-defg-hij",
        ingest_token=ingest_token,
        voice_token=voice_token,
    )

    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT ingest_token_hash, voice_token_hash FROM meetings WHERE id = :id"),
                {"id": created.id},
            )
        ).one()
    assert ingest_token not in tuple(row)
    assert voice_token not in tuple(row)
    assert await meetings.by_ingest_token(ingest_token) == created
    assert await meetings.by_voice_token(voice_token) == created
    assert await meetings.by_ingest_token(row.ingest_token_hash) is None
