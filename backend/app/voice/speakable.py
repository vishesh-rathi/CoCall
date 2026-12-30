"""A spoken answer's text, made into sentences fit for the voice (ADR 0015).

The model's text arrives in small pieces; each whole sentence goes to Bulbul as soon as it is
written, so speech starts with the first one and an Interruption wastes little. Anything that
reads badly aloud (Markdown, links, citations) is dropped, and so is any Wake Phrase or
`@CoCall`, so the Agent can never invoke itself, aloud or in chat.
"""

import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AbstractAsyncContextManager, aclosing, nullcontext
from typing import cast

from app.core.sentences import cut
from app.voice.wake import addressed

_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
_CITATION = re.compile(r"\s*(?:\[(?:P?\d+(?:,\s*P?\d+)*)\]|【[^】]*】)")
_MENTION = re.compile(r"@\s*co\s*-?\s*call\b[\s,:;.\-\u2013\u2014]*", re.I)
_LINE_MARKERS = re.compile(r"^\s*(?:#{1,6}\s+|[-*•]\s+|\d{1,2}[.)]\s+|>\s*)")
_EMPHASIS = re.compile(r"(\*{1,3}|_{2,3}|`+)")
_SPACES = re.compile(r"\s{2,}")


def speakable(sentence: str) -> str:
    """`sentence` as it should be said: no Markdown, links, citations, Wake Phrase or
    `@CoCall`; empty if nothing is left to say."""
    text = _URL.sub("", sentence)
    text = _CITATION.sub("", text)
    text = _MENTION.sub("", text)
    text = _LINE_MARKERS.sub("", text)
    text = _EMPHASIS.sub("", text)
    rest = addressed(text)
    if rest is not None:
        text = rest
    text = _SPACES.sub(" ", text).strip()
    return text if any(char.isalnum() for char in text) else ""


class Sentences:
    """Cuts streamed text into whole sentences as they are written."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, delta: str) -> list[str]:
        """The sentences `delta` completes, oldest first."""
        whole, self._pending = cut(self._pending + delta)
        return [s for s in map(str.strip, whole) if s]

    def rest(self) -> str:
        """What is left once the text ends: the last sentence, if it had no full stop."""
        rest, self._pending = self._pending.strip(), ""
        return rest


async def spoken_sentences(text: AsyncIterator[str], max_chars: int) -> AsyncIterator[str]:
    """Each speakable sentence of the streamed `text`, as soon as it is whole, until `max_chars`
    are used: the sentence that doesn't fit ends it, so a first sentence that long is cut at a
    word instead. Stops reading `text` once done with it."""
    sentences = Sentences()
    used = 0
    async with closing(text):
        finished = False
        while not finished:
            try:
                delta = await anext(text)
                ready = sentences.feed(delta)
            except StopAsyncIteration:
                finished = True
                ready = [sentences.rest()]
            for sentence in ready:
                said = speakable(sentence)
                if not said:
                    continue
                if used + len(said) + (1 if used else 0) > max_chars:
                    if used == 0:
                        yield _cut_at_word(said, max_chars)
                    return
                used += len(said) + (1 if used else 0)
                yield said


def closing(text: AsyncIterator[str]) -> AbstractAsyncContextManager[object]:
    """Closes `text` on leaving, if it is a generator, so whatever feeds it stops too."""
    if isinstance(text, AsyncGenerator):
        return aclosing(cast("AsyncGenerator[str]", text))
    return nullcontext()


def _cut_at_word(text: str, max_chars: int) -> str:
    head = text[:max_chars]
    space = head.rfind(" ")
    return (head[:space] if space > 0 else head).rstrip(",;: \u2013\u2014")
