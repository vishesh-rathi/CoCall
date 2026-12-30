"""What every kind of Artifact is drafted as, and how its text is tidied and checked."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.artifacts.blocks import (
    BOLD,
    TRANSCRIPT_SOURCE,
    Block,
    cited_passages,
    passage_id,
    printable,
)
from app.artifacts.figures import KnownFigures, unsupported
from app.artifacts.pages import estimated_pages
from app.materials import Passage


@dataclass(frozen=True, slots=True)
class Draft:
    title: str
    blocks: tuple[Block, ...]
    passages: tuple[Passage, ...]
    """What was retrieved, numbered P1, P2… in order: the blocks' sources refer to them."""
    said_from: datetime | None = None
    """When the first line drawn on was said; None if the Transcript wasn't drawn on."""
    requested_at: datetime | None = None
    """When this Version was asked for, which the Transcript drawn on runs up to; None for the
    Artifact's own request."""
    subtitle: str = ""
    """The line under the title that frames it; empty for none."""
    left_out: tuple[str, ...] = ()
    """Files ticked but not drawn on, as they were still being read."""
    unsupported_in_heading: tuple[str, ...] = ()
    """The Unsupported Figures of the title and subtitle; each block holds its own."""

    @property
    def unsupported_figures(self) -> int:
        in_blocks = sum(len(block.unsupported) for block in self.blocks)
        return len(self.unsupported_in_heading) + in_blocks

    def words(self) -> int:
        return sum(len(text.split()) for block in self.blocks for text in block.texts())

    def pages(self, *, warning: bool) -> float:
        """The A4 pages it fills laid out, with the Internal warning if `warning`."""
        cited = self.cited()
        materials = {passage.filename for passage in cited_passages(self.passages, cited)}
        source_lines = len(materials) + (TRANSCRIPT_SOURCE in cited) + bool(self.left_out)
        return estimated_pages(
            self.title,
            self.subtitle,
            self.blocks,
            warning=warning,
            source_lines=source_lines,
            heading_note=bool(self.unsupported_in_heading),
        )

    def cited(self) -> set[str]:
        """Every source its blocks cite."""
        return {source for block in self.blocks for source in block.sources}


@dataclass(frozen=True, slots=True)
class Checker:
    """What a Version's text is checked against: the figures its sources state, and their text."""

    known: KnownFigures
    sourced: str
    """The sources' text, casefolded, to look links and addresses up in."""

    def flags(self, text: str) -> list[str]:
        """Figures, links, email addresses and phone numbers in `text` that no source states."""
        return [*unsupported(text, self.known), *unsourced_contacts(text, self.sourced)]


_CONTACT = re.compile(
    r"(?:https?://|www\.)[^\s<>()\[\]]+[^\s<>()\[\].,;:!?'\"]"
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|(?<![\w.,₹$€£-])(?:\+\d[\d ()-]{8,}\d|0?[6-9]\d{4}[ -]?\d{5}|0\d{2,4}[ -]\d{6,8}"
    r"|1[ -]?[89]00[ -]\d{3}[ -]\d{3,4}|\(\d{3}\) ?\d{3}-\d{4}|\d{3}-\d{3}-\d{4})(?![\w-]|[.,]\d)"
)
"""A phone number is one with a country code, or as India or North America writes theirs: any
other run of digits may be a quantity, a date ("2027-01-05") or a range of years."""
_LIST_MARK = re.compile(r"^\s*(?:[-*•▪◦\u2013]|\d{1,2}[.)])\s+")


def unsourced_contacts(text: str, sourced: str) -> list[str]:
    """Links, email addresses and phone numbers in `text` that `sourced` (casefolded) lacks."""
    return [m.group() for m in _CONTACT.finditer(text) if m.group().casefold() not in sourced]


def unmarked(item: str) -> str:
    """A list item without a bullet or number the model wrote into it: the layout adds one."""
    return _LIST_MARK.sub("", item, count=1)


def tidy(text: str) -> str:
    """Trimmed, with bold markers only in pairs: an unpaired one is dropped."""
    text = printable(text).strip()
    return text if text.count(BOLD) % 2 == 0 else text.replace(BOLD, "")


def one_line(text: str) -> str:
    """`text` on one line, its runs of space one space."""
    return " ".join(printable(text).split())


def plain(text: str) -> str:
    """A title's or heading's text: one line, without markup or closing punctuation."""
    text = one_line(text.replace(BOLD, "")).lstrip("#").strip()
    return text.rstrip(".:;").strip()


def even_rows(rows: list[list[str]]) -> tuple[tuple[str, ...], ...]:
    """Every row as wide as the header: short rows padded, long ones cut."""
    if not rows:
        return ()
    width = len(rows[0])
    return tuple(tuple((row + [""] * width)[:width]) for row in rows if any(c.strip() for c in row))


def cited_sources(cited: list[str], passage_count: int, *, transcript: bool) -> tuple[str, ...]:
    """Only sources that exist: "T" if the Transcript was drawn on, and passage ids really
    retrieved."""
    real = {passage_id(n): passage_id(n) for n in range(1, passage_count + 1)}
    if transcript:
        real["T"] = TRANSCRIPT_SOURCE
    written = (source.strip().upper() for source in cited)
    return tuple(dict.fromkeys(real[source] for source in written if source in real))


def written_sources(sources: Sequence[str]) -> list[str]:
    """A block's sources as the model writes them: `cited_sources` the other way."""
    return ["T" if source == TRANSCRIPT_SOURCE else source for source in sources]


def version_json(title: str, subtitle: str, **content: object) -> str:
    """A Version of `content` as the model writes one; without a `title`, neither title nor
    subtitle is shown."""
    titled = {"title": title, "subtitle": subtitle} if title else {}
    return json.dumps(titled | content, ensure_ascii=False, indent=1)
