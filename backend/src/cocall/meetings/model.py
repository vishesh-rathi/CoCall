from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from cocall.accounts.model import UserId
from cocall.transcript.model import MeetingId


class Platform(StrEnum):
    GOOGLE_MEET = "google_meet"
    ZOOM = "zoom"
    TEAMS = "teams"


class MeetingStatus(StrEnum):
    CREATED = "created"
    JOINING = "joining"
    IN_CALL = "in_call"
    ENDED = "ended"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Meeting:
    id: MeetingId
    owner_id: UserId
    platform: Platform
    url: str
    recall_bot_id: str | None
    status: MeetingStatus
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    # Normalized emails of the Owner's Delegates; granting them is issue 08.
    delegate_emails: frozenset[str] = field(default_factory=frozenset[str])
