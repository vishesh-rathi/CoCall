from uuid import uuid4

from cocall.db import SessionFactory
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.meetings.repository import MeetingRepository


async def test_a_created_meeting_can_be_read_back(session_factory: SessionFactory) -> None:
    repository = MeetingRepository(session_factory)

    created = await repository.create(platform=Platform.ZOOM, url="https://zoom.us/j/123456789")

    assert await repository.get(created.id) == Meeting(
        id=created.id,
        platform=Platform.ZOOM,
        url="https://zoom.us/j/123456789",
        recall_bot_id=None,
        status=MeetingStatus.CREATED,
        started_at=None,
        ended_at=None,
    )


async def test_an_unknown_meeting_reads_as_none(session_factory: SessionFactory) -> None:
    assert await MeetingRepository(session_factory).get(uuid4()) is None
