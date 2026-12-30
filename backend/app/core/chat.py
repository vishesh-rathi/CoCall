"""Text for a meeting's chat, which takes messages of a limited length."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SpokenReply:
    """Generated speech may wait for the floor or go to chat. Check its sources at delivery."""

    text: AsyncIterator[str]
    check_sources: Callable[[], Awaitable[bool]] | None = None

    async def may_share(self) -> bool:
        return self.check_sources is None or await self.check_sources()


TOO_MANY_QUESTIONS = (
    "I'm getting more questions than I can answer right now. Please ask again in a minute."
)
"""Posted at most once a minute in a meeting over its Invocation limits, in place of silence."""

_MAX_NAME = 40


def addressed_to(name: str, text: str) -> str:
    """`text` for one of several people waiting for an answer: "To Ravi: ..."."""
    name = " ".join(name.split())
    if not name:
        return text
    return f"To {name if len(name) <= _MAX_NAME else name[: _MAX_NAME - 1] + '…'}: {text}"


def fit_chat(text: str, limit: int) -> str:
    """At most `limit` characters, cut at the last sentence end that fits if one does in the back
    half, else at the last word, with "…" for what was left out."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    sentence_end = max(cut.rfind(end) for end in (". ", "। ", "? ", "! "))
    if sentence_end >= limit // 2:
        return cut[: sentence_end + 1]
    word_end = cut.rfind(" ")
    return (cut[:word_end] if word_end > 0 else cut).rstrip(",;: ") + "…"
