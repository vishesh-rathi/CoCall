from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from app.accounts.model import UserId
from app.transcript.model import MeetingId


class Platform(StrEnum):
    GOOGLE_MEET = "google_meet"
    ZOOM = "zoom"
    TEAMS = "teams"

    @property
    def label(self) -> str:
        return _PLATFORM_LABELS[self]


_PLATFORM_LABELS = {
    Platform.GOOGLE_MEET: "Google Meet",
    Platform.ZOOM: "Zoom",
    Platform.TEAMS: "Microsoft Teams",
}


class MeetingStatus(StrEnum):
    CREATED = "created"
    JOINING = "joining"
    IN_CALL = "in_call"
    ENDED = "ended"
    FAILED = "failed"

    @property
    def over(self) -> bool:
        """The call has ended, or the Agent never got in: final."""
        return self in (MeetingStatus.ENDED, MeetingStatus.FAILED)


class MeetingPhase(StrEnum):
    """Whether a meeting is still on, for work that outlives a request (the Verifier)."""

    ACTIVE = "active"
    OVER = "over"
    GONE = "gone"
    """Deleted: nothing more is done for it."""


@dataclass(frozen=True, slots=True)
class Meeting:
    id: MeetingId
    owner_id: UserId
    platform: Platform
    url: str
    bot_id: str | None
    status: MeetingStatus
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    # Normalized emails of the Delegates the Owner has granted access to.
    delegate_emails: frozenset[str] = field(default_factory=frozenset[str])
    web_checks: bool = True
    """Whether Web-eligible Claims may be searched on the web (ADR 0012); the Owner's switch."""
    voice: bool = False
    """Whether anyone in the call may ask the Agent aloud (ADR 0015); chosen on joining, as it
    decides which bot is sent."""
    client_name: str | None = None
    """The company the call is with, as the Owner named it: no web search may carry it."""
    voice_muted: bool = False
    chat_muted: bool = False
    """Whether the Owner or a Delegate muted the Agent's voice, or its answers in chat; kept
    with the meeting so a restart mid-call doesn't undo them."""
    failure_reason: str | None = None
    """Why the Agent never got in, or dropped out, in one plain sentence; None unless failed."""
    deleted_at: datetime | None = None
    deleted_by: str | None = None
    owners_side: frozenset[str] = field(default_factory=frozenset[str])
    """Participant keys the Owner or a Delegate marked as speaking for the Owner (the Owner's
    Side): only their lines back a figure CoCall states to the meeting. Empty: nobody marked
    yet, and anyone but the asker does."""
