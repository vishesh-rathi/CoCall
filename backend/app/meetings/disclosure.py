"""The Disclosure Notice the Agent posts in meeting chat on joining."""

from app.bridge import CHAT_LIMIT

_UNNAMED = "CoCall is transcribing this meeting"
_PREFIX = _UNNAMED + " for "
_SUFFIX = "."
PROCESSING = (
    " Its audio and text are processed by third-party AI services to transcribe and answer."
)
"""Who processes what was said, as India's DPDP Act asks a notice to say (security review F6)."""
_HOW_TO_ASK_ALOUD = ' Say "Hey CoCall" to ask me something.'
AI_DISCLAIMER = (
    " I'm an AI: my answers can be wrong, so please check anything important against the"
    " source material rather than relying on me alone."
)
"""Said once to everyone in the call (ADR 0016)."""
_ELLIPSIS = "…"


def disclosure_notice(owner_name: str | None, *, voice: bool = False) -> str:
    """The notice for a meeting, short enough for one chat message: who it is transcribed for,
    that third-party AI services process it, and the reminder that the Agent is an AI and can be
    wrong; with `voice`, it also says how to ask it aloud. An Owner without a name is named by
    nothing else, such as their email, which the other company would read."""
    suffix = _SUFFIX + PROCESSING + (_HOW_TO_ASK_ALOUD if voice else "") + AI_DISCLAIMER
    name = (owner_name or "").strip()
    if not name:
        return _UNNAMED + suffix
    room = CHAT_LIMIT - len(_PREFIX) - len(suffix)
    if len(name) > room:
        name = name[: room - len(_ELLIPSIS)] + _ELLIPSIS
    return f"{_PREFIX}{name}{suffix}"
