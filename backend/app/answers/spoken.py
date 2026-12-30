"""A spoken answer's text: a stream from the model, screened sentence by sentence, with a web lookup
in between if the model asks for one."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from enum import Enum, auto

from app.answers.gathered import Gathered
from app.answers.guardrails import SourceFigures, dropped, unsafe_reason
from app.answers.prompts import (
    ARTIFACT_MARK,
    SEARCH_END,
    SEARCH_MARK,
    SPOKEN_WEB_FOUND,
    SPOKEN_WEB_OFFER,
)
from app.answers.web import WebSource
from app.core.sentences import cut
from app.llm import StreamingModel

log = logging.getLogger(__name__)

SPOKEN_OUTPUT_TOKENS = 1_500
"""Room for a few sentences in an Indic script, which takes more tokens than English."""
_MAX_MARK_CHARS = 200


async def spoken_text(
    model: StreamingModel,
    gathered: Gathered,
    prompt: str,
    *,
    system: Callable[[str], str],
    look_up: Callable[[str], Awaitable[tuple[str, Sequence[WebSource]]]],
    refusal: Callable[[], Awaitable[str]],
) -> AsyncGenerator[str]:
    """`system` gives the instructions with what they say of the web; `look_up` answers a query
    with a prompt preamble and the pages it came from; `refusal` words the fixed reply to an
    Artifact asked for aloud."""
    screening = _Screening(gathered.meeting_figures())
    asked: _Mark = None
    first = model.stream(
        task="speak-answer",
        system=system(SPOKEN_WEB_OFFER if gathered.web else ""),
        prompt=prompt,
        max_output_tokens=SPOKEN_OUTPUT_TOKENS,
    )
    async with aclosing(first):
        async for delta in first:
            screening.held += delta
            asked = _reply_mark(screening.held.lstrip(), gathered.web)
            if isinstance(asked, _Artifact | _Search):
                break
            for sentence in screening.ready() if asked is None else []:
                yield sentence
    if asked is _Artifact.ASKED:
        log.info("Refused an Artifact request asked aloud in meeting %s", gathered.meeting_id)
        yield await refusal()
        return
    if isinstance(asked, _Search):
        looked_up, found = await look_up(asked.query)
        second = model.stream(
            task="speak-answer-from-web",
            system=system(SPOKEN_WEB_FOUND),
            prompt=looked_up + prompt,
            max_output_tokens=SPOKEN_OUTPUT_TOKENS,
        )
        screening = _Screening(gathered.meeting_figures(found))
        async with aclosing(_sayable(second, screening)) as sentences:
            async for sentence in sentences:
                yield sentence
    for sentence in screening.rest():
        yield sentence


async def _sayable(reply: AsyncGenerator[str], screening: "_Screening") -> AsyncGenerator[str]:
    """The whole sentences of `reply` that may be said, as they are written; what is left
    unfinished stays held in `screening`."""
    async with aclosing(reply):
        async for delta in reply:
            screening.held += delta
            for sentence in screening.ready():
                yield sentence


class _Waiting(Enum):
    FOR_THE_REST = auto()
    """The reply so far may still become a mark."""


class _Artifact(Enum):
    ASKED = auto()


@dataclass(frozen=True, slots=True)
class _Search:
    query: str


type _Mark = _Waiting | _Artifact | _Search | None
"""What a reply so far asks for; None when it is an answer to say."""


def _reply_mark(lead: str, web: bool) -> _Mark:
    if _marks(lead, ARTIFACT_MARK):
        return _Artifact.ASKED if lead.startswith(ARTIFACT_MARK) else _Waiting.FOR_THE_REST
    if not (web and _marks(lead, SEARCH_MARK)):
        return None
    if SEARCH_END not in lead and len(lead) <= _MAX_MARK_CHARS:
        return _Waiting.FOR_THE_REST
    return _Search(lead.removeprefix(SEARCH_MARK).split(SEARCH_END, 1)[0].strip())


@dataclass(slots=True)
class _Screening:
    """A reply as it streams in: what is `held` of it, and the figures it may state."""

    figures: SourceFigures
    held: str = ""

    def ready(self) -> list[str]:
        """The whole sentences held that may be said, taken out of it."""
        whole, self.held = cut(self.held)
        return _screened(whole, self.figures)

    def rest(self) -> list[str]:
        """Everything still held that may be said, at the end of the reply."""
        whole, unfinished = cut(self.held)
        return _screened([*whole, unfinished], self.figures)


def _marks(lead: str, mark: str) -> bool:
    """Whether a reply so far is, or may still become, `mark`."""
    return bool(lead) and mark.startswith(lead[: len(mark)])


def _screened(sentences: Sequence[str], figures: SourceFigures) -> list[str]:
    """The `sentences` that pass the guardrails."""
    kept: list[str] = []
    for sentence in sentences:
        if (reason := unsafe_reason(sentence, figures)) is None:
            kept.append(sentence)
        else:
            dropped(reason, "a spoken answer")
    return kept
