from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

type MeetingId = UUID


@dataclass(frozen=True, slots=True)
class Participant:
    """A person in a meeting as identified by the meeting bridge."""

    key: str
    name: str


@dataclass(frozen=True, slots=True)
class Utterance:
    meeting_id: MeetingId
    participant: Participant
    started_at: datetime
    ended_at: datetime
    text: str
    language: str | None


@dataclass(frozen=True, slots=True)
class Transcript:
    """A meeting's Utterances as spoken, ordered by when each started."""

    meeting_id: MeetingId
    utterances: tuple[Utterance, ...]


class UtteranceSink(Protocol):
    """Where finalized Utterances go: storage, live push to the Companion Panel, etc."""

    async def accept(self, utterance: Utterance) -> None: ...
