"""The Disclosure Notice the Agent posts in meeting chat on joining."""

MEET_CHAT_LIMIT = 500

_PREFIX = "CoCall is transcribing this meeting for "
_SUFFIX = "."
_ELLIPSIS = "…"


def disclosure_notice(owner_name: str) -> str:
    """The notice for a meeting, short enough for Google Meet's chat limit, the tightest one."""
    name = owner_name.strip()
    room = MEET_CHAT_LIMIT - len(_PREFIX) - len(_SUFFIX)
    if len(name) > room:
        name = name[: room - len(_ELLIPSIS)] + _ELLIPSIS
    return f"{_PREFIX}{name}{_SUFFIX}"
