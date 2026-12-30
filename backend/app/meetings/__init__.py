"""Meetings, their Owner and Delegates: access policy and use cases."""

from app.meetings.access import Role, can_manage, can_view, role_of
from app.meetings.disclosure import disclosure_notice
from app.meetings.links import NotACallLinkError, UnsupportedMeetingUrlError
from app.meetings.model import Meeting, MeetingPhase, MeetingStatus, Platform
from app.meetings.repository import MeetingRepository
from app.meetings.service import (
    AGENT_POLL_INTERVAL_S,
    EveryContents,
    JoinLimits,
    MeetingBridge,
    MeetingContents,
    MeetingNotFoundError,
    MeetingOverError,
    Meetings,
    NotOwnerError,
    TooManyActiveMeetingsError,
    TooManyJoinsError,
)

__all__ = [
    "AGENT_POLL_INTERVAL_S",
    "EveryContents",
    "JoinLimits",
    "Meeting",
    "MeetingBridge",
    "MeetingContents",
    "MeetingNotFoundError",
    "MeetingOverError",
    "MeetingPhase",
    "MeetingRepository",
    "MeetingStatus",
    "Meetings",
    "NotACallLinkError",
    "NotOwnerError",
    "Platform",
    "Role",
    "TooManyActiveMeetingsError",
    "TooManyJoinsError",
    "UnsupportedMeetingUrlError",
    "can_manage",
    "can_view",
    "disclosure_notice",
    "role_of",
]
