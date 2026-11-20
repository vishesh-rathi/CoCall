from dataclasses import dataclass
from datetime import datetime, timedelta

from cocall.transcript.model import MeetingId


@dataclass(frozen=True, slots=True)
class CleanTurn:
    """One speaker's consecutive Utterances, cleaned; `offset` is from the meeting's first word."""

    speaker: str
    offset: timedelta
    text: str
    translation: str | None = None


@dataclass(frozen=True, slots=True)
class CleanExport:
    meeting_id: MeetingId
    started_at: datetime | None
    turns: tuple[CleanTurn, ...]
