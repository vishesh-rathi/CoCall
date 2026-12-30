"""Shared vocabulary of the meeting bridge (ADR 0001): what `meetings` asks of a bot, what `ingest`
reads of the stream it sends, and what the `recall` adapter answers, so neither side imports the
other."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.speech.model import AudioChunk
from app.transcript.model import MeetingId, Participant, Utterance

CHAT_LIMIT = 500
"""Characters per chat message: Google Meet's limit, the tightest of the platforms."""


class BotPhase(StrEnum):
    JOINING = "joining"
    """On its way in, including waiting to be admitted."""
    IN_CALL = "in_call"
    LEFT = "left"
    """Out of the call for good: it left, was removed or refused, or the call ended."""
    FAILED = "failed"
    """The bridge gave up on the bot with an error."""
    UNKNOWN = "unknown"
    """A status the bridge reported that CoCall doesn't recognise yet."""


class BotTrouble(StrEnum):
    """Why a bot never got into its call, or dropped out of it, as far as the bridge can tell."""

    REFUSED = "refused"
    """Someone in the call turned it away."""
    NOT_ADMITTED = "not_admitted"
    """Nobody let it in from the waiting room in time."""
    NOT_STARTED = "not_started"
    ALREADY_OVER = "already_over"
    BAD_LINK = "bad_link"
    """No such call: a link mistyped or expired."""
    WRONG_PASSCODE = "wrong_passcode"
    SIGN_IN_NEEDED = "sign_in_needed"
    """The call takes only signed-in, invited or registered people."""
    LOCKED_OR_FULL = "locked_or_full"
    BLOCKED = "blocked"
    """The call's settings keep bots like CoCall out."""


class BridgeError(Exception):
    """The bridge failed, refused, or sent something unreadable."""


class UnreadableMessageError(BridgeError):
    """A realtime message isn't what it was read as, or anything CoCall knows."""


class AgentNotSentError(BridgeError):
    """The bridge answered that it sent no bot. Any other failure to send one leaves open
    whether a bot is on its way."""

    bad_link: bool = False
    """The bridge refused the meeting link itself."""


@dataclass(frozen=True, slots=True)
class BotStatus:
    phase: BotPhase
    since: datetime | None = None
    """When the bot entered `phase`, by the bridge's own clock; None if it didn't say. A
    meeting's start and end come from here, not from when CoCall happened to ask: polling runs
    every few seconds, and not at all while the backend is down."""
    trouble: BotTrouble | None = None
    """Why it left or failed; None if nothing went wrong, or the bridge didn't say."""


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """A message someone posted in the meeting's chat, as the bridge relays it."""

    sender: Participant
    text: str
    sent_at: datetime


class TranscriptReader(Protocol):
    """Reads one meeting's stream when the bridge transcribes it itself."""

    def read(self, message: str | bytes) -> Utterance | None:
        """None for a message that only informs later ones. Raises UnreadableMessageError."""
        ...


class BridgeMessages(Protocol):
    """How to read what the bridge streams from a call. Every read raises
    UnreadableMessageError for a message of another kind."""

    @property
    def transcribes(self) -> bool:
        """The bridge sends its own transcripts, read by `transcript_reader`, instead of audio."""
        ...

    @property
    def reconnects_within(self) -> timedelta:
        """How long after losing its connection the bridge may still open another."""
        ...

    def audio(self, message: str | bytes) -> AudioChunk: ...

    def chat(self, message: str | bytes) -> ChatMessage: ...

    def transcript_reader(self, meeting_id: MeetingId) -> TranscriptReader: ...
