from uuid import uuid4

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
