from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from cocall.transcript.model import MeetingId


class Platform(StrEnum):
    GOOGLE_MEET = "google_meet"
    ZOOM = "zoom"
    TEAMS = "teams"


class MeetingStatus(StrEnum):
    CREATED = "created"
    IN_CALL = "in_call"
    ENDED = "ended"


@dataclass(frozen=True, slots=True)
class Meeting:
    id: MeetingId
    platform: Platform
    url: str
    recall_bot_id: str | None
    status: MeetingStatus
    started_at: datetime | None
    ended_at: datetime | None
