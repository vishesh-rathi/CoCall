"""A spoken answer's text: a stream from the model, screened sentence by sentence, with a web lookup
in between if the model asks for one."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing

from app.answers.gathered import Gathered
from app.answers.guardrails import SourceFigures, dropped, source_figures, unsafe_reason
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
    figures = gathered.meeting_figures()
    query: str | None = None
    refused = False
    held = ""
    first = model.stream(
        task="speak-answer",
        system=system(SPOKEN_WEB_OFFER if gathered.web else ""),
        prompt=prompt,
        max_output_tokens=SPOKEN_OUTPUT_TOKENS,
    )
    async with aclosing(first):
        async for delta in first:
            held += delta
            lead = held.lstrip()
            if _marks(lead, ARTIFACT_MARK):
                if lead.startswith(ARTIFACT_MARK):
                    refused = True
                    break
                continue  # Perhaps the Artifact mark: wait for the rest of it.
            if gathered.web and _marks(lead, SEARCH_MARK):
                if SEARCH_END in lead or len(lead) > _MAX_MARK_CHARS:
                    query = lead.removeprefix(SEARCH_MARK).split(SEARCH_END, 1)[0].strip()
                    break
                continue  # Perhaps the search mark: wait for the rest of it.
            whole, held = cut(held)
            for sentence in _screened(whole, figures):
                yield sentence
    if refused:
        log.info("Refused an Artifact request asked aloud in meeting %s", gathered.meeting_id)
        yield await refusal()
        return
    if query is not None:
        looked_up, found = await look_up(query)
        figures |= source_figures(s.text for s in found)
        held = ""
        second = model.stream(
            task="speak-answer-from-web",
            system=system(SPOKEN_WEB_FOUND),
            prompt=looked_up + prompt,
            max_output_tokens=SPOKEN_OUTPUT_TOKENS,
        )
        async with aclosing(second):
            async for delta in second:
                whole, held = cut(held + delta)
                for sentence in _screened(whole, figures):
                    yield sentence
    whole, rest = cut(held)
    for sentence in _screened([*whole, rest], figures):
        yield sentence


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
