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


class UtteranceSink(Protocol):
    """Where finalized Utterances go: storage, live push to the Companion Panel, etc."""

    async def accept(self, utterance: Utterance) -> None: ...
