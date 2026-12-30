"""What every Artifact file says and marks alike, whichever renderer lays it out: the byline, the
Sources, the notes and warnings, and where its Unsupported Figures stand in a text."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from app.artifacts.blocks import BOLD, TRANSCRIPT_SOURCE, cited_passages
from app.artifacts.drafting import Draft
from app.artifacts.figures import finder
from app.artifacts.model import Artifact
from app.core.ist import IST, format_ist

INTERNAL_WARNING = "Includes Internal Materials — review before sharing."
UNSUPPORTED_NOTE = "⚠ Not found in the call or Materials: "
FLAG = " ⚠"
SOURCES_HEADING = "Sources"
AI_NOTE = (
    "Written by CoCall, an AI, from the call and its Materials. It can be wrong: check anything "
    "important against the source before you rely on it or send it."
)
FONT = "Calibri"


def byline(artifact: Artifact, meeting: str, draft: Draft | None = None) -> str:
    """The meeting, who it was prepared for, and the day this Version was asked for."""
    asked = (draft.requested_at if draft else None) or artifact.created_at
    day = asked.astimezone(IST).strftime("%d-%b-%Y")
    return f"{meeting} · Prepared by CoCall for {artifact.requested_by} · {day}"


def source_lines(artifact: Artifact, draft: Draft) -> list[str]:
    """What the blocks cite: each Material once, with its places in the order retrieved, then
    the Transcript from its first line drawn on to the request; last, the files ticked that
    couldn't be read in time."""
    cited = draft.cited()
    places: dict[str, list[str]] = {}
    for passage in cited_passages(draft.passages, cited):
        located = places.setdefault(passage.filename, [])
        if passage.location and passage.location not in located:
            located.append(passage.location)
    lines = [
        f"{filename}, {_joined(located)}" if located else filename
        for filename, located in places.items()
    ]
    if TRANSCRIPT_SOURCE in cited and draft.said_from is not None:
        lines.append(
            f"The call's Transcript, {format_ist(draft.said_from)} to "
            f"{format_ist(draft.requested_at or artifact.created_at)} (IST)"
        )
    if draft.left_out:
        named = _joined([f"“{name}”" for name in draft.left_out])
        them = "it" if len(draft.left_out) == 1 else "them"
        lines.append(f"Not used: {named}. CoCall was still reading {them} when this was written.")
    return lines


def _joined(places: list[str]) -> str:
    return places[0] if len(places) == 1 else f"{', '.join(places[:-1])} and {places[-1]}"


@dataclass(frozen=True, slots=True)
class Segment:
    """A stretch of a text set one way."""

    text: str
    bold: bool
    flagged: bool = False
    """Part of an Unsupported Figure."""
    closes: bool = False
    """The last part of one: its ⚠ follows."""


def segments(text: str, figures: Iterable[str]) -> Iterator[Segment]:
    """`text` cut where what **marks** bold or one of `figures` starts and ends. A figure is found
    in the text as read, so a bold mark inside it doesn't hide it."""
    parts = text.split(BOLD)
    read = "".join(parts)
    pattern = finder(figures)
    spans = [match.span() for match in pattern.finditer(read)] if pattern else []
    start = 0
    for n, part in enumerate(parts):
        at, end, bold = start, start + len(part), n % 2 == 1
        for first, last in spans:
            if last <= at or first >= end:
                continue
            if first > at:
                yield Segment(read[at:first], bold)
                at = first
            stop = min(last, end)
            yield Segment(read[at:stop], bold, flagged=True, closes=stop == last)
            at = stop
        if at < end:
            yield Segment(read[at:end], bold)
        start = end
