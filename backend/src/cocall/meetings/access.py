"""Who may see and manage a meeting: its Owner and Delegates, never platform roles (ADR 0002)."""

from cocall.accounts import User, normalize_email
from cocall.meetings.model import Meeting


def can_view(user: User, meeting: Meeting) -> bool:
    if can_manage(user, meeting):
        return True
    return normalize_email(user.email) in meeting.delegate_emails


def can_manage(user: User, meeting: Meeting) -> bool:
    """Owner-only operations: granting and revoking Delegates, deleting the meeting."""
    return user.id == meeting.owner_id
