from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.accounts import User
from app.meetings.access import Role, can_manage, can_view, role_of
from app.meetings.model import Meeting, MeetingStatus, Platform

OWNER = User(id=uuid4(), email="asha@example.com", name="Asha")
DELEGATE = User(id=uuid4(), email="Ravi@Example.com", name="Ravi")
STRANGER = User(id=uuid4(), email="mallory@example.com", name="Mallory")


def a_meeting(*, delegate_emails: frozenset[str] = frozenset()) -> Meeting:
    return Meeting(
        id=uuid4(),
        owner_id=OWNER.id,
        platform=Platform.GOOGLE_MEET,
        url="https://meet.google.com/abc-defg-hij",
        bot_id=None,
        status=MeetingStatus.CREATED,
        created_at=datetime(2026, 11, 20, tzinfo=UTC),
        started_at=None,
        ended_at=None,
        delegate_emails=delegate_emails,
    )


@pytest.mark.parametrize(
    ("user", "view", "manage"),
    [(OWNER, True, True), (DELEGATE, True, False), (STRANGER, False, False)],
)
def test_who_may_view_and_manage_the_meeting(user: User, view: bool, manage: bool) -> None:
    # The Delegate signs in as Ravi@Example.com: emails match whatever their case.
    meeting = a_meeting(delegate_emails=frozenset({"ravi@example.com"}))

    assert (can_view(user, meeting), can_manage(user, meeting)) == (view, manage)


def test_each_person_s_role_in_the_meeting() -> None:
    meeting = a_meeting(delegate_emails=frozenset({"ravi@example.com"}))

    assert role_of(OWNER, meeting) is Role.OWNER
    assert role_of(DELEGATE, meeting) is Role.DELEGATE
    assert role_of(STRANGER, meeting) is None
