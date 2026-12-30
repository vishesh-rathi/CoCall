"""What an Artifact is made of: the model writes blocks, our renderer lays them out (ADR 0019)."""

import re
from collections.abc import Collection, Iterable
from enum import StrEnum

from pydantic import BaseModel

TRANSCRIPT_SOURCE = "transcript"
"""A block's source when it rests on what was said; otherwise a passage id ("P3")."""


def passage_id(number: int) -> str:
    """The id the model cites the `number`th passage by."""
    return f"P{number}"


def cited_passages[T](passages: Iterable[T], sources: Collection[str]) -> list[T]:
    """Those of `passages`, numbered P1, P2… in order, that `sources` cite."""
    return [p for number, p in enumerate(passages, start=1) if passage_id(number) in sources]


class BlockKind(StrEnum):
    HEADING = "heading"
    SUBHEADING = "subheading"
    PARAGRAPH = "paragraph"
    BULLETS = "bullets"
    NUMBERED = "numbered"
    TABLE = "table"
    SHEET = "sheet"
    """A Spreadsheet's table: `rows` its header and data, `formulas` and `totals` by column."""
    SLIDE = "slide"
    """One of a Deck's slides: `slide` holds it, `text` its title (ADR 0021)."""


BOLD = "**"
"""Text between a pair of these is bold: the only markup the model may write, in paragraphs,
list items and table cells."""


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def printable(text: str) -> str:
    """`text` without the control characters no Office file can hold."""
    return _CONTROL.sub(" ", text)


class Total(StrEnum):
    """What a sheet's totals row shows under a column."""

    SUM = "sum"
    AVERAGE = "average"
    MIN = "min"
    MAX = "max"
    COUNT = "count"


class SlideLayout(StrEnum):
    """What a Deck's slide shows; the renderer lays each one out (ADR 0021). The Title slide is
    the renderer's own, from the Deck's title."""

    SECTION = "section"
    """A divider: `title`, and `lead` under it."""
    BULLETS = "bullets"
    """`points`, under an optional `lead`."""
    TWO_COLUMNS = "two_columns"
    """Two `columns` side by side, each a heading over its points: a comparison."""
    KEY_FIGURES = "key_figures"
    """Two to four `figures`, each a large value over its label."""
    CHART = "chart"
    """`rows` as a chart of `chart`'s kind: categories down, numeric series across."""
    TABLE = "table"
    """`rows`, the first its header."""
    PROCESS = "process"
    """`points` as steps in order: a process or timeline."""
    QUOTE = "quote"
    """`quote` in the words said, and its `speaker`."""
    CLOSING = "closing"
    """The way forward: `points` as next steps, under an optional `lead`."""


class ChartKind(StrEnum):
    BAR = "bar"
    """Horizontal bars: categories with long names, or many of them."""
    COLUMN = "column"
    LINE = "line"
    """A trend over time."""
    DOUGHNUT = "doughnut"
    """Parts of one whole: a single series."""


class SlideColumn(BaseModel, frozen=True):
    heading: str
    points: tuple[str, ...] = ()


class KeyFigure(BaseModel, frozen=True):
    value: str
    """The figure as written, such as "₹40 lakh" or "12.5%"."""
    label: str


class Slide(BaseModel, frozen=True):
    """One slide as the model fills its layout in: the fields its layout doesn't use are empty."""

    layout: SlideLayout
    title: str
    lead: str = ""
    """One line under the title: a section's subtitle, a slide's takeaway, a chart's caption."""
    points: tuple[str, ...] = ()
    columns: tuple[SlideColumn, ...] = ()
    figures: tuple[KeyFigure, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    """A table's rows or a chart's data, the first row the header."""
    chart: ChartKind | None = None
    quote: str = ""
    speaker: str = ""
    notes: str = ""
    """The speaker notes: what to say, and anything the slide leaves out."""
    covered: bool = True
    """False for a slide an Outline asks for that the sources hold nothing for: it keeps its
    title and says so."""

    def texts(self) -> list[str]:
        """Every piece of text it shows, its speaker notes included."""
        return [
            self.title,
            self.lead,
            *self.points,
            *(text for column in self.columns for text in (column.heading, *column.points)),
            *(text for figure in self.figures for text in (figure.value, figure.label)),
            *(cell for row in self.rows for cell in row),
            self.quote,
            self.speaker,
            self.notes,
        ]


class Block(BaseModel, frozen=True):
    kind: BlockKind
    text: str = ""
    """A heading's, subheading's or paragraph's text."""
    items: tuple[str, ...] = ()
    """A bulleted or numbered list's items."""
    rows: tuple[tuple[str, ...], ...] = ()
    """A table's rows, the first its header."""
    formulas: tuple[str, ...] = ()
    """A sheet's formula for each column, by column name (`artifacts.formulas`); "" for a
    column filled from the sources."""
    totals: tuple[str, ...] = ()
    """A sheet's total for each column under its last row, a `Total`; "" for none."""
    sources: tuple[str, ...] = ()
    """`TRANSCRIPT_SOURCE` and the ids of the passages it rests on; empty for framing."""
    unsupported: tuple[str, ...] = ()
    """Its Unsupported Figures, as written: flagged in the file."""
    slide: Slide | None = None
    """A Deck's slide; None for every other kind."""

    def texts(self) -> list[str]:
        """Every piece of text it shows."""
        if self.slide is not None:
            return self.slide.texts()
        return [self.text, *self.items, *(cell for row in self.rows for cell in row)]
