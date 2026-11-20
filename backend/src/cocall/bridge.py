"""Shared vocabulary of the meeting bridge (ADR 0001): what `meetings` asks of a bot and the
`recall` adapter answers, so neither imports the other."""

from enum import StrEnum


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
