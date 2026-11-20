"""Meetings, their Owner and Delegates: access policy and use cases."""

from cocall.meetings.access import Role, can_manage, can_view, role_of
from cocall.meetings.disclosure import disclosure_notice
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.meetings.repository import MeetingRepository
from cocall.meetings.service import (
    MeetingBridge,
    MeetingNotFoundError,
    Meetings,
    NotOwnerError,
    UnsupportedMeetingUrlError,
    platform_of,
)

__all__ = [
    "Meeting",
    "MeetingBridge",
    "MeetingNotFoundError",
    "MeetingRepository",
    "MeetingStatus",
    "Meetings",
    "NotOwnerError",
    "Platform",
    "Role",
    "UnsupportedMeetingUrlError",
    "can_manage",
    "can_view",
    "disclosure_notice",
    "platform_of",
    "role_of",
]
