"""`MeetingChat` (voice and chat Invocations alike): the meeting's chat, posted to by the Agent."""

from dataclasses import dataclass, field

from app.transcript.model import MeetingId


@dataclass
class FakeChat:
    fails: bool = False
    posted: list[tuple[MeetingId, str]] = field(default_factory=list[tuple[MeetingId, str]])

    @property
    def messages(self) -> list[str]:
        """What was posted, in any meeting."""
        return [message for _, message in self.posted]

    async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None:
        if self.fails:
            raise RuntimeError("Recall is down")
        self.posted.append((meeting_id, message))
