"""Who may see and manage a meeting: its Owner and Delegates, never platform roles (ADR 0002)."""

from enum import StrEnum

from cocall.accounts import User, normalize_email
from cocall.meetings.model import Meeting


class Role(StrEnum):
    OWNER = "owner"
    DELEGATE = "delegate"


def role_of(user: User, meeting: Meeting) -> Role | None:
    """The user's role in the meeting; None for anyone who may not see it."""
    if user.id == meeting.owner_id:
        return Role.OWNER
    if normalize_email(user.email) in meeting.delegate_emails:
        return Role.DELEGATE
    return None


def can_view(user: User, meeting: Meeting) -> bool:
    return role_of(user, meeting) is not None


def can_manage(user: User, meeting: Meeting) -> bool:
    """Owner-only operations: granting and revoking Delegates, deleting the meeting."""
    return role_of(user, meeting) is Role.OWNER
