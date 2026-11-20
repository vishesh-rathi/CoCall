from datetime import UTC, datetime
from uuid import uuid4

from cocall.accounts import User
from cocall.meetings.access import can_manage, can_view
from cocall.meetings.model import Meeting, MeetingStatus, Platform

OWNER = User(id=uuid4(), email="asha@example.com", name="Asha")
DELEGATE = User(id=uuid4(), email="Ravi@Example.com", name="Ravi")
STRANGER = User(id=uuid4(), email="mallory@example.com", name="Mallory")


def a_meeting(*, delegate_emails: frozenset[str] = frozenset()) -> Meeting:
    return Meeting(
        id=uuid4(),
        owner_id=OWNER.id,
        platform=Platform.GOOGLE_MEET,
        url="https://meet.google.com/abc-defg-hij",
        recall_bot_id=None,
        status=MeetingStatus.CREATED,
        created_at=datetime(2026, 11, 20, tzinfo=UTC),
        started_at=None,
        ended_at=None,
        delegate_emails=delegate_emails,
    )


def test_the_owner_can_view_their_meeting() -> None:
    assert can_view(OWNER, a_meeting())


def test_a_delegate_can_view_the_meeting_whatever_the_case_of_their_email() -> None:
    assert can_view(DELEGATE, a_meeting(delegate_emails=frozenset({"ravi@example.com"})))


def test_anyone_else_cannot_view_the_meeting() -> None:
    assert not can_view(STRANGER, a_meeting(delegate_emails=frozenset({"ravi@example.com"})))


def test_only_the_owner_can_manage_the_meeting() -> None:
    meeting = a_meeting(delegate_emails=frozenset({"ravi@example.com"}))

    assert can_manage(OWNER, meeting)
    assert not can_manage(DELEGATE, meeting)
    assert not can_manage(STRANGER, meeting)
