"""What every realtime event Recall sends has in common: its name, around the event's own data."""

from pydantic import AwareDatetime, BaseModel, Field

from app.transcript.model import Participant


class _Envelope[Data](BaseModel):
    data: Data


class RealtimeEvent[Name: str, Data](BaseModel):
    event: Name
    data: _Envelope[Data]


class RecallTimestamp(BaseModel):
    absolute: AwareDatetime


class RecallParticipant(BaseModel):
    id: int
    name: str | None = Field(default=None, max_length=200)

    def to_participant(self) -> Participant:
        key = str(self.id)
        return Participant(key=key, name=(self.name or "").strip() or f"Participant {key}")
