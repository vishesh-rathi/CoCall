"""Who may see a meeting: its Owner and Delegates, never platform roles (ADR 0002)."""

from cocall.accounts import User, normalize_email
from cocall.meetings.model import Meeting


def can_view(user: User, meeting: Meeting) -> bool:
    if user.id == meeting.owner_id:
        return True
    return normalize_email(user.email) in meeting.delegate_emails
