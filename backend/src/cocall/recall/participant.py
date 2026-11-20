"""The participant object Recall attaches to every realtime event."""

from pydantic import BaseModel

from cocall.transcript.model import Participant


class RecallParticipant(BaseModel):
    id: int
    name: str | None

    def to_participant(self) -> Participant:
        key = str(self.id)
        return Participant(key=key, name=self.name or f"Participant {key}")
