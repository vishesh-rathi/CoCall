"""A drafted Deck as a PPTX laid out like a consultant's deck (ADR 0021), in its Theme (ADR 0022):

- drawn on the Theme's template: its master and backgrounds, its fonts by reference, colours
  from its scheme (`themes.palette_of`), each readable on what it sits on; amber only for
  Unsupported Figures; content slides on its blank layout, an Uploaded Theme's cover and
  section slides on its own title and section layouts;
- a Title slide: the title, its subtitle, the byline, and the Internal warning when ticked;
- each slide in its layout, under its headline and takeaway: bullets, columns side by side, key
  figures as cards, PowerPoint's own editable charts, tables with a shaded header, steps joined
  in a row, a quote; one an Outline asked for that the sources don't cover says so;
- a list, table, set of figures or steps longer than its layout fits carries on to a
  "(continued)" slide, so nothing is dropped;
- each Unsupported Figure amber and highlighted where it stands, listed at the slide's foot;
- speaker notes with the sources each slide rests on;
- a Sources slide closing with the AI note every export carries (ADR 0016);
- the deck's title and slide number in every footer, and a fade between slides.
"""

import math
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from io import BytesIO
from typing import Any, cast

from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_MARKER_STYLE
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.presentation import Presentation as PresentationFile
from pptx.slide import Slide as PptxSlide
from pptx.slide import SlideLayout as PptxLayout
from pptx.text.text import TextFrame, _Paragraph  # pyright: ignore[reportPrivateUsage]
from pptx.util import Emu, Inches, Length, Pt

from app.artifacts.blocks import (
    TRANSCRIPT_SOURCE,
    Block,
    ChartKind,
    Slide,
    SlideLayout,
    cited_passages,
)
from app.artifacts.drafting import Draft
from app.artifacts.figures import figure_of, held
from app.artifacts.house_style import (
    AI_NOTE,
    FLAG,
    INTERNAL_WARNING,
    SOURCES_HEADING,
    UNSUPPORTED_NOTE,
    byline,
    segments,
    source_lines,
)
from app.artifacts.model import DEFAULT_THEME, Artifact, Source
from app.artifacts.themes import (
    BLACK,
    DEFAULT_MARGIN,
    TITLE_TYPES,
    WHITE,
    DeckTemplate,
    Palette,
    blank_layout,
    content_margins,
    contrast,
    cover_layout,
    open_template,
    palette_of,
    preset_template,
    slide_size,
    text_on,
    type_scale,
)

NOT_COVERED = "Not covered in the call or Materials."
CONTINUED = " (continued)"


@dataclass(frozen=True, slots=True)
class _Style:
    """What the deck being rendered is drawn in: its Theme's colours, width and type, and the
    layouts slides are added on."""

    colours: Palette
    width: int
    """The slides' width in EMU; every Theme's are `SLIDE_HEIGHT` tall."""
    left: int
    """Where content starts, from the left edge: where the Theme's own titles do."""
    right: int
    """How far content keeps from the right edge."""
    type_scale: float
    """Type sizes, chosen for Calibri, are multiplied by this for the Theme's fonts."""
    blank: PptxLayout
    title: PptxLayout | None
    """The Theme's own cover layout, used for an Uploaded Theme."""
    section: PptxLayout | None

    @property
    def content_width(self) -> int:
        return self.width - self.left - self.right


_STYLE: ContextVar[_Style] = ContextVar("deck_style")
"""Set by `to_pptx` for the one render it runs: renders run on worker threads, each in a context
of its own, so concurrent decks never see each other's Theme."""


def _style() -> _Style:
    return _STYLE.get()


def _colours() -> Palette:
    return _STYLE.get().colours


_BODY_BOTTOM = Inches(6.35)
_FLAG_TOP = Inches(6.45)
_FOOTER_TOP = Inches(7.0)
_COVER_FOOT = Inches(6.95)
_COVER_HEAD = Inches(0.3)
_COVER_LINE = Inches(1.0)
"""Room an Uploaded Theme's cover must leave under its own text for the byline and warning."""
_GAP = Inches(0.3)

_PER_SLIDE_POINTS = 6
_PER_SLIDE_FIGURES = 4
_PER_SLIDE_COLUMNS = 3
_PER_SLIDE_ROWS = 7
"""Table rows under the header that fit one slide at a readable size."""
_PER_SLIDE_SOURCES = 8
_LABELLED_CATEGORIES = 8
"""Charts with more categories than this leave values to the axis, not to labels."""


@dataclass(frozen=True, slots=True)
class Page:
    """One slide of the file: a Deck slide, or the part of one that fits."""

    slide: Slide
    flagged: tuple[str, ...]
    """The Unsupported Figures it holds, its speaker notes included."""

    @property
    def on_slide(self) -> tuple[str, ...]:
        """Those the audience sees: a figure only in the notes is noted there alone."""
        shown = self.slide.model_copy(update={"notes": ""}).texts()
        return held(self.flagged, shown)


@dataclass(frozen=True, slots=True)
class _Box:
    """A shape's place on the slide, in EMU."""

    left: int
    top: int
    width: int
    height: int

    @property
    def place(self) -> tuple[Length, Length, Length, Length]:
        """Left, top, width and height as python-pptx takes them."""
        return Emu(self.left), Emu(self.top), Emu(self.width), Emu(self.height)


def to_pptx(
    artifact: Artifact, draft: Draft, meeting: str, template: DeckTemplate | None = None
) -> bytes:
    """The deck, drawn on `template`: CoCall's default Preset when none is given."""
    template = template or preset_template(DEFAULT_THEME)
    deck = open_template(template.content)
    deck.core_properties.title = draft.title
    deck.core_properties.subject = meeting
    deck.core_properties.author = "CoCall"
    # A Preset is CoCall's own design; an Uploaded Theme's content keeps to its own margins.
    left, right = content_margins(deck) if template.own_covers else (DEFAULT_MARGIN, DEFAULT_MARGIN)
    style = _Style(
        colours=palette_of(deck),
        width=slide_size(deck)[0],
        left=left,
        right=right,
        type_scale=type_scale(deck),
        blank=blank_layout(deck),
        title=cover_layout(deck, "title") if template.own_covers else None,
        section=cover_layout(deck, "secHead") if template.own_covers else None,
    )
    token = _STYLE.set(style)
    try:
        _title_slide(deck, artifact, draft, meeting)
        number = 1
        for block in draft.blocks:
            for page in pages_of(block):
                number += 1
                _content_slide(deck, page, draft, number, cited=_cited(block, draft))
        for lines in _chunks(source_lines(artifact, draft), _PER_SLIDE_SOURCES) or [[]]:
            number += 1
            _sources_slide(deck, lines, draft.title, number)
    finally:
        _STYLE.reset(token)
    out = BytesIO()
    deck.save(out)
    return out.getvalue()


def pages_of(block: Block) -> list[Page]:
    """The block's slide as the slides of the file: more than one when its content is longer
    than its layout fits, each after the first "(continued)"."""
    slide = block.slide
    if slide is None:
        return []
    parts = _split(slide)
    continued = [
        part
        if at == 0
        else part.model_copy(update={"title": f"{slide.title}{CONTINUED}", "lead": "", "notes": ""})
        for at, part in enumerate(parts)
    ]
    return [Page(part, held(block.unsupported, part.texts())) for part in continued]


def _split(slide: Slide) -> list[Slide]:
    match slide.layout:
        case SlideLayout.BULLETS | SlideLayout.CLOSING | SlideLayout.PROCESS:
            chunks = _chunks(slide.points, _PER_SLIDE_POINTS)
            return [slide.model_copy(update={"points": tuple(c)}) for c in chunks] or [slide]
        case SlideLayout.KEY_FIGURES:
            chunks = _chunks(slide.figures, _PER_SLIDE_FIGURES)
            return [slide.model_copy(update={"figures": tuple(c)}) for c in chunks]
        case SlideLayout.TABLE:
            header, *rows = slide.rows
            chunks = _chunks(rows, _PER_SLIDE_ROWS)
            return [slide.model_copy(update={"rows": (header, *c)}) for c in chunks] or [slide]
        case SlideLayout.TWO_COLUMNS:
            parts: list[Slide] = []
            for group in _chunks(slide.columns, _PER_SLIDE_COLUMNS):
                deepest = max(len(column.points) for column in group)
                for at in range(max(1, math.ceil(deepest / _PER_SLIDE_POINTS))):
                    start = at * _PER_SLIDE_POINTS
                    columns = tuple(
                        c.model_copy(update={"points": c.points[start : start + _PER_SLIDE_POINTS]})
                        for c in group
                    )
                    parts.append(slide.model_copy(update={"columns": columns}))
            return parts
        case _:
            return [slide]


def _chunks[T](items: Sequence[T], size: int) -> list[list[T]]:
    return [list(items[at : at + size]) for at in range(0, len(items), size)]


def _cited(block: Block, draft: Draft) -> list[str]:
    """The Materials and places the block rests on, and the Transcript, for the notes."""
    cited = [
        f"{passage.filename}, {passage.location}" if passage.location else passage.filename
        for passage in cited_passages(draft.passages, block.sources)
    ]
    if TRANSCRIPT_SOURCE in block.sources:
        cited.append("the call's Transcript")
    return list(dict.fromkeys(cited))


# Slides


def _title_slide(deck: PresentationFile, artifact: Artifact, draft: Draft, meeting: str) -> None:
    by = byline(artifact, meeting, draft)
    internal = Source.INTERNAL in artifact.request.sources
    flagged = draft.unsupported_in_heading
    if (layout := _style().title) is not None:
        lines = [draft.subtitle] if draft.subtitle else []
        slide = _on_layout(deck, layout, draft.title, lines, flagged)
        # The byline and the Internal warning keep clear of the Theme's own title and
        # subtitle: at the foot if they leave room there, else at the top.
        lowest = max(((p.top or 0) + (p.height or 0) for p in slide.placeholders), default=0)
        top = _COVER_FOOT if lowest <= _COVER_FOOT - _COVER_LINE else _COVER_HEAD
        by_box = _full_width(top, Inches(0.3))
        colour = text_on(deck, layout)
        _byline(_write(slide, by_box, by, size=Pt(11), color=colour), flagged, colour)
        if internal:
            below = top + Inches(0.4) if top == _COVER_HEAD else top - Inches(0.55)
            _warning(slide, _Box(_style().left, below, Inches(6.2), Inches(0.45)))
        _fade(slide)
        return
    colours = _colours()
    slide = _new_slide(deck, background=colours.cover)
    _bar(slide, _Box(_style().left, Inches(2.2), Inches(1.1), Inches(0.08)), colours.cover_accent)
    _write(
        slide,
        _full_width(Inches(2.45), Inches(1.9)),
        draft.title,
        flagged,
        size=_fit(draft.title, 40, 60),
        color=colours.on_cover,
        bold=True,
        heading=True,
    )
    if draft.subtitle:
        subtitle = _full_width(Inches(4.4), Inches(0.9))
        _write(slide, subtitle, draft.subtitle, flagged, size=Pt(20), color=colours.cover_soft)
    foot = _full_width(Inches(6.2), Inches(0.5))
    frame = _write(slide, foot, by, size=Pt(14), color=colours.cover_soft)
    _byline(frame, flagged, colours.cover_soft)
    if internal:
        _warning(slide, _Box(_style().left, Inches(5.45), Inches(6.2), Inches(0.5)))
    _fade(slide)


def _byline(frame: TextFrame, flagged: Sequence[str], colour: RGBColor) -> None:
    """Under the byline, what the title or subtitle states that no source does."""
    if flagged:
        note = UNSUPPORTED_NOTE + ", ".join(flagged)
        _rich(frame.add_paragraph(), note, size=Pt(11), color=colour)


def _content_slide(
    deck: PresentationFile, page: Page, draft: Draft, number: int, *, cited: Sequence[str]
) -> None:
    content = page.slide
    if content.layout is SlideLayout.SECTION and content.covered:
        slide = _section_slide(deck, page, draft.title, number)
    else:
        slide = _new_slide(deck)
        top = _headline(slide, content, page.flagged)
        body = _full_width(top, _BODY_BOTTOM - top)
        if content.covered:
            _LAYOUTS[content.layout](slide, content, body, page.flagged)
        else:
            _not_covered(slide, body)
        if page.on_slide:
            _flag_note(slide, page.on_slide, _colours().warning)
        _footer(slide, draft.title, number)
    _notes(slide, content, page.flagged, cited)
    _fade(slide)


def _section_slide(deck: PresentationFile, page: Page, title: str, number: int) -> PptxSlide:
    """A divider, on an Uploaded Theme's own section layout if it has one."""
    content = page.slide
    if (layout := _style().section) is not None:
        lines = [content.lead] if content.lead else []
        slide = _on_layout(deck, layout, content.title, lines, page.flagged)
        colour = text_on(deck, layout)
    else:
        slide = _new_slide(deck, background=_colours().cover)
        _section(slide, content, page.flagged)
        _footer(slide, title, number, on_cover=True)
        colour = _colours().on_cover
    if page.on_slide:
        _flag_note(slide, page.on_slide, colour)
    return slide


def _sources_slide(deck: PresentationFile, lines: Sequence[str], title: str, number: int) -> None:
    slide = _new_slide(deck)
    top = _headline(slide, Slide(layout=SlideLayout.BULLETS, title=SOURCES_HEADING))
    muted = _colours().muted
    if lines:
        listed = _full_width(top, Inches(5.6) - top)
        _list(slide, listed, lines, size=Pt(16), color=muted, space_after=8)
    note = _full_width(Inches(5.75), Inches(0.8))
    _write(slide, note, AI_NOTE, size=Pt(12), color=muted, italic=True, anchor=MSO_ANCHOR.BOTTOM)
    _footer(slide, title, number)
    _fade(slide)


def _new_slide(deck: PresentationFile, *, background: RGBColor | None = None) -> PptxSlide:
    """A slide on the Theme's blank layout, emptied of any placeholder the layout brings."""
    slide = deck.slides.add_slide(_style().blank)
    for placeholder in list(slide.placeholders):
        _remove(placeholder)
    if background is not None:
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = background
    return slide


def _on_layout(
    deck: PresentationFile,
    layout: PptxLayout,
    title: str,
    lines: Sequence[str],
    flagged: Sequence[str],
) -> PptxSlide:
    """A slide on one of an Uploaded Theme's own layouts, in its own type and places: `title`
    in its title, `lines` in its subtitle or body; any placeholder left empty removed, so no
    "Click to add text" is left behind."""
    slide = deck.slides.add_slide(layout)
    titled = written = False
    for placeholder in list(slide.placeholders):
        kind = placeholder.placeholder_format.type
        frame: TextFrame | None = getattr(placeholder, "text_frame", None)
        if frame is not None and not titled and kind in TITLE_TYPES:
            _rich(frame.paragraphs[0], title, flagged)
            titled = True
        elif frame is not None and not written and lines and kind in _SUBTITLES:
            for at, line in enumerate(lines):
                _rich(_paragraph(frame, at), line, flagged)
            written = True
        else:
            _remove(placeholder)
    if not titled:
        box = _full_width(Inches(2.4), Inches(1.8))
        size, ink = _fit(title, 40, 60), _colours().ink
        _write(slide, box, title, flagged, size=size, color=ink, heading=True)
    if lines and not written:
        frame = _text(slide, _full_width(Inches(4.4), Inches(1.2)))
        for at, line in enumerate(lines):
            _rich(_paragraph(frame, at), line, flagged, size=Pt(18), color=_colours().muted)
    return slide


_SUBTITLES = frozenset({PP_PLACEHOLDER.SUBTITLE, PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT})


def _remove(shape: Any) -> None:
    element: Any = shape.element
    element.getparent().remove(element)


def _headline(slide: PptxSlide, content: Slide, flagged: Sequence[str] = ()) -> int:
    """The slide's title, the accent rule under it and its takeaway; where the body starts."""
    _write(
        slide,
        _full_width(Inches(0.4), Inches(0.9)),
        content.title,
        flagged,
        size=_fit(content.title, 30, 55),
        color=_colours().ink,
        bold=True,
        heading=True,
        anchor=MSO_ANCHOR.BOTTOM,
    )
    _bar(slide, _Box(_style().left, Inches(1.4), Inches(0.9), Inches(0.06)), _colours().accent)
    if not content.lead or content.layout is SlideLayout.QUOTE:
        return Inches(1.75)
    lead = _full_width(Inches(1.6), Inches(0.65))
    _write(slide, lead, content.lead, flagged, size=Pt(18), color=_colours().muted)
    return Inches(2.4)


def _section(slide: PptxSlide, content: Slide, flagged: Sequence[str]) -> None:
    colours = _colours()
    _bar(slide, _Box(_style().left, Inches(2.75), Inches(1.1), Inches(0.08)), colours.cover_accent)
    _write(
        slide,
        _full_width(Inches(3.0), Inches(1.3)),
        content.title,
        flagged,
        size=_fit(content.title, 40, 50),
        color=colours.on_cover,
        bold=True,
        heading=True,
    )
    if content.lead:
        lead = _full_width(Inches(4.35), Inches(1.0))
        _write(slide, lead, content.lead, flagged, size=Pt(20), color=colours.cover_soft)


# Layouts: each draws a slide's content in `body`, its Unsupported Figures `flagged`.


type _Layout = Callable[[PptxSlide, Slide, _Box, Sequence[str]], None]


def _bullets(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    size = _list_size(content.points)
    _list(slide, body, content.points, flagged, size=size, color=_colours().ink, space_after=14)


def _closing(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    """Next steps, each beside its number in a teal disc."""
    count = len(content.points)
    row = min(Inches(0.85), (body.height - _GAP) // max(count, 1))
    disc = min(Inches(0.5), row - Inches(0.15))
    size = _list_size(content.points)
    for at, point in enumerate(content.points):
        top = body.top + at * row
        _disc(slide, _Box(body.left, top, disc, disc), str(at + 1), _colours().accent, Pt(16))
        beside = _Box(body.left + disc + Inches(0.3), top, body.width - disc - Inches(0.3), row)
        _write(slide, beside, point, flagged, size=size, color=_colours().ink)


def _columns(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    deepest = max(len(column.points) for column in content.columns)
    height = min(body.height, Inches(1.5) + deepest * Inches(0.62))
    row = _Box(body.left, body.top, body.width, height)
    for box, column in zip(_across(row, len(content.columns)), content.columns, strict=True):
        _card(slide, box)
        inner = _inset(box, Inches(0.3))
        _write(
            slide,
            _Box(inner.left, inner.top, inner.width, Inches(0.6)),
            column.heading,
            flagged,
            size=Pt(20),
            color=_colours().strong,
            bold=True,
            heading=True,
        )
        below = _Box(inner.left, inner.top + Inches(0.75), inner.width, inner.height - Inches(0.75))
        size = Pt(16) if len(content.columns) > 2 else _list_size(column.points, largest=18)
        _list(slide, below, column.points, flagged, size=size, color=_colours().ink, space_after=8)


def _key_figures(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    height = min(body.height, Inches(2.6))
    row = _Box(body.left, body.top + (body.height - height) // 3, body.width, height)
    boxes = _across(row, len(content.figures))
    size = _figure_size(
        max(len(figure.value) for figure in content.figures), _inset(boxes[0], Inches(0.3)).width
    )
    for box, figure in zip(boxes, content.figures, strict=True):
        _card(slide, box)
        inner = _inset(box, Inches(0.3))
        value_height = inner.height * 3 // 5
        _write(
            slide,
            _Box(inner.left, inner.top, inner.width, value_height),
            figure.value,
            flagged,
            size=size,
            color=_colours().strong,
            bold=True,
            heading=True,
            anchor=MSO_ANCHOR.BOTTOM,
        )
        label_top = inner.top + value_height + Inches(0.1)
        label = _Box(inner.left, label_top, inner.width, inner.height * 2 // 5)
        _write(slide, label, figure.label, flagged, size=Pt(16), color=_colours().muted)


def _chart(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    header, *rows = content.rows
    kind = content.chart or ChartKind.COLUMN
    # Bars plot from the bottom up: given last to first, they read top-down in the sources' order.
    plotted = rows[::-1] if kind is ChartKind.BAR else rows
    # python-pptx's chart API is untyped: it is reached only through `Any`, here.
    series = [[_number(row[at]) for row in plotted] for at in range(1, len(header))]
    whole = all(value is None or value.is_integer() for values in series for value in values)
    # Labels and axis follow the data's format: thousands grouped, as the tables write them.
    data: Any = CategoryChartData(number_format="#,##0" if whole else "#,##0.0#")
    data.categories = [row[0] for row in plotted]
    for name, values in zip(header[1:], series, strict=True):
        data.add_series(name, values)
    shapes: Any = slide.shapes
    chart: Any = shapes.add_chart(_CHART_TYPES[kind], *body.place, data).chart
    chart.has_title = False  # The slide's headline and takeaway say what it shows.
    chart.font.size = _scaled(Pt(14))
    chart.font.color.rgb = _colours().ink
    series_count = len(header) - 1
    chart.has_legend = series_count > 1 or kind is ChartKind.DOUGHNUT
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    plot = chart.plots[0]
    if len(rows) <= _LABELLED_CATEGORIES or kind is ChartKind.DOUGHNUT:
        plot.has_data_labels = True
        plot.data_labels.font.size = _scaled(Pt(12))
        plot.data_labels.font.color.rgb = _colours().ink
    if kind is ChartKind.DOUGHNUT:
        palette = _colours().series
        for at, point in enumerate(plot.series[0].points):
            colour = palette[at % len(palette)]
            _solid(point.format.fill, colour)
            # A slice's label sits on the slice.
            point.data_label.font.size = _scaled(Pt(12))
            point.data_label.font.color.rgb = _on(colour)
        return
    plot.gap_width = 60
    for at, series in enumerate(plot.series):
        colour = _colours().series[at % len(_colours().series)]
        if kind is ChartKind.LINE:
            series.format.line.color.rgb = colour
            series.format.line.width = Pt(3)
            series.smooth = False
            series.marker.style = XL_MARKER_STYLE.CIRCLE
            series.marker.size = 8
            _solid(series.marker.format.fill, colour)
            series.marker.format.line.color.rgb = colour
        else:
            _solid(series.format.fill, colour)
    chart.value_axis.has_major_gridlines = True
    chart.value_axis.major_gridlines.format.line.color.rgb = _colours().soft
    chart.value_axis.format.line.fill.background()
    chart.value_axis.tick_labels.font.color.rgb = _colours().muted
    chart.category_axis.tick_labels.font.color.rgb = _colours().ink
    chart.category_axis.format.line.color.rgb = _colours().soft


_CHART_TYPES = {
    ChartKind.BAR: XL_CHART_TYPE.BAR_CLUSTERED,
    ChartKind.COLUMN: XL_CHART_TYPE.COLUMN_CLUSTERED,
    ChartKind.LINE: XL_CHART_TYPE.LINE_MARKERS,
    ChartKind.DOUGHNUT: XL_CHART_TYPE.DOUGHNUT,
}


def _table(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    rows, columns = len(content.rows), len(content.rows[0])
    row_height = min(Inches(0.6), body.height // rows)
    left, top, width, _ = body.place
    table = slide.shapes.add_table(rows, columns, left, top, width, Emu(row_height * rows)).table
    # Office's default table style rules every cell in white, stark on a dark Theme: with none,
    # the header's fill and the banded rows alone set the rows apart.
    grid: Any = table._tbl  # pyright: ignore[reportPrivateUsage]
    style: Any = grid.tblPr.find(qn("a:tableStyleId"))
    if style is None:
        style = _xml(f"<a:tableStyleId {nsdecls('a')}/>")
        grid.tblPr.append(style)
    style.text = _PLAIN_TABLE
    size = Pt(14) if columns <= 4 else Pt(12)
    for r, values in enumerate(content.rows):
        table.rows[r].height = Emu(row_height)
        for c, value in enumerate(values):
            cell = table.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(0.12)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            header = r == 0
            colours = _colours()
            _solid(
                cell.fill,
                colours.strong if header else colours.band if r % 2 == 0 else colours.background,
            )
            frame = cell.text_frame
            frame.word_wrap = True
            paragraph = frame.paragraphs[0]
            if not header and figure_of(value) is not None:
                paragraph.alignment = PP_ALIGN.RIGHT
            colour = colours.on_strong if header else colours.ink
            _rich(paragraph, value, flagged, size=size, color=colour, bold=header)


_PLAIN_TABLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
"""Office's "No Style, No Grid" table style."""


def _process(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    """The steps in a row of numbered discs on a line, each step's text under its disc."""
    count = len(content.points)
    width = body.width // count
    disc = Inches(0.75)
    middle = body.top + Inches(0.6)
    line_top = middle + disc // 2 - Inches(0.02)
    _bar(
        slide,
        _Box(body.left + width // 2, line_top, width * (count - 1), Inches(0.04)),
        _colours().soft,
    )
    size = Pt(16) if count > 4 else Pt(18)
    for at, step in enumerate(content.points):
        centre = body.left + width * at + width // 2
        place = _Box(centre - disc // 2, middle, disc, disc)
        _disc(slide, place, str(at + 1), _colours().strong, Pt(20))
        under = _Box(
            centre - width // 2 + Inches(0.1),
            middle + disc + Inches(0.3),
            width - Inches(0.2),
            Inches(2.4),
        )
        ink = _colours().ink
        _write(slide, under, step, flagged, size=size, color=ink, align=PP_ALIGN.CENTER)


def _quote(slide: PptxSlide, content: Slide, body: _Box, flagged: Sequence[str]) -> None:
    mark = _Box(body.left, body.top - Inches(0.2), Inches(1.2), Inches(1.6))
    _write(slide, mark, "“", size=Pt(120), color=_colours().accent, bold=True)
    left = body.left + Inches(1.3)
    said = _Box(left, body.top + Inches(0.3), body.width - Inches(1.3), Inches(3.6))
    size = Pt(28) if len(content.quote) <= 160 else Pt(22) if len(content.quote) <= 320 else Pt(18)
    frame = _write(
        slide, said, content.quote, flagged, size=size, color=_colours().ink, italic=True
    )
    if content.speaker:
        speaker = frame.add_paragraph()
        speaker.space_before = Pt(18)
        _rich(
            speaker, f"— {content.speaker}", flagged, size=Pt(18), color=_colours().muted, bold=True
        )


def _not_covered(slide: PptxSlide, body: _Box) -> None:
    _write(
        slide,
        body,
        NOT_COVERED,
        size=Pt(24),
        color=_colours().muted,
        italic=True,
        anchor=MSO_ANCHOR.MIDDLE,
        align=PP_ALIGN.CENTER,
    )


_LAYOUTS: dict[SlideLayout, _Layout] = {
    # A section has a slide of its own (`_section`), and an uncovered slide shows no layout.
    SlideLayout.BULLETS: _bullets,
    SlideLayout.TWO_COLUMNS: _columns,
    SlideLayout.KEY_FIGURES: _key_figures,
    SlideLayout.CHART: _chart,
    SlideLayout.TABLE: _table,
    SlideLayout.PROCESS: _process,
    SlideLayout.QUOTE: _quote,
    SlideLayout.CLOSING: _closing,
}


# What every slide carries


def _footer(slide: PptxSlide, title: str, number: int, *, on_cover: bool = False) -> None:
    colour = _colours().cover_soft if on_cover else _colours().muted
    style = _style()
    left = _Box(style.left, _FOOTER_TOP, style.content_width - Inches(1), Inches(0.3))
    _write(slide, left, title, size=Pt(10), color=colour)
    right = _Box(style.width - style.right - Inches(1), _FOOTER_TOP, Inches(1), Inches(0.3))
    _write(slide, right, str(number), size=Pt(10), color=colour, align=PP_ALIGN.RIGHT)


def _flag_note(slide: PptxSlide, flagged: Sequence[str], colour: RGBColor) -> None:
    note = UNSUPPORTED_NOTE + ", ".join(flagged)
    box = _full_width(_FLAG_TOP, Inches(0.45))
    _write(slide, box, note, size=Pt(12), color=colour)


def _notes(slide: PptxSlide, content: Slide, flagged: Sequence[str], cited: Sequence[str]) -> None:
    lines = [content.notes] if content.notes else []
    if not content.covered:
        lines.append(NOT_COVERED)
    if flagged:
        lines.append(UNSUPPORTED_NOTE + ", ".join(flagged))
    if cited:
        lines.append(f"Sources: {'; '.join(cited)}.")
    if lines:
        slide.notes_slide.notes_text_frame.text = "\n\n".join(lines)  # pyright: ignore[reportOptionalMemberAccess]


def _warning(slide: PptxSlide, box: _Box) -> None:
    frame = _shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, box, _colours().warning)
    frame.margin_left = frame.margin_right = Inches(0.2)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    colour = _colours().on_warning
    _rich(frame.paragraphs[0], INTERNAL_WARNING, size=Pt(14), color=colour, bold=True)


def _fade(slide: PptxSlide) -> None:
    """A fade into the slide: `p:transition` goes right after the colour map, or the slide's
    tree when there is none."""
    transition = _xml(f'<p:transition {nsdecls("p")} spd="med"><p:fade/></p:transition>')
    element: Any = slide.element
    anchor = element.find(qn("p:clrMapOvr"))
    (anchor if anchor is not None else element.find(qn("p:cSld"))).addnext(transition)


# Shapes and text


def _full_width(top: int, height: int) -> _Box:
    """`height` from `top`, as wide as the slide's content."""
    return _Box(_style().left, top, _style().content_width, height)


def _write(
    slide: PptxSlide,
    box: _Box,
    text: str,
    flagged: Iterable[str] = (),
    *,
    size: Pt,
    color: RGBColor,
    bold: bool = False,
    italic: bool = False,
    heading: bool = False,
    anchor: MSO_ANCHOR = MSO_ANCHOR.TOP,
    align: PP_ALIGN | None = None,
) -> TextFrame:
    """`text`, as `_rich` sets it, in a text box of its own at `box`."""
    frame = _text(slide, box, anchor)
    paragraph = frame.paragraphs[0]
    if align is not None:
        paragraph.alignment = align
    _rich(
        paragraph, text, flagged, size=size, color=color, bold=bold, italic=italic, heading=heading
    )
    return frame


def _list(
    slide: PptxSlide,
    box: _Box,
    points: Sequence[str],
    flagged: Iterable[str] = (),
    *,
    size: Pt,
    color: RGBColor,
    space_after: int,
) -> None:
    """`points` bulleted in a text box at `box`."""
    frame = _text(slide, box)
    for at, point in enumerate(points):
        paragraph = _paragraph(frame, at)
        _bullet(paragraph, _colours().accent, space_after=space_after)
        _rich(paragraph, point, flagged, size=size, color=color)


def _text(slide: PptxSlide, box: _Box, anchor: MSO_ANCHOR = MSO_ANCHOR.TOP) -> TextFrame:
    frame = slide.shapes.add_textbox(*box.place).text_frame
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Emu(0)
    frame.vertical_anchor = anchor
    return frame


def _paragraph(frame: TextFrame, at: int) -> _Paragraph:
    return frame.paragraphs[0] if at == 0 else frame.add_paragraph()


def _rich(
    paragraph: _Paragraph,
    text: str,
    flagged: Iterable[str] = (),
    *,
    size: Pt | None = None,
    color: RGBColor | None = None,
    bold: bool = False,
    italic: bool = False,
    heading: bool = False,
) -> None:
    """`text` as runs: what **marks** bold, and each of `flagged` amber and highlighted where it
    stands, with a ⚠ after it. In a `size` of ours, they take the Theme's body font, or its
    heading font; without one, a layout's placeholder keeps its own type."""
    themed = size is not None
    font = (_HEADING_FONT if heading else _BODY_FONT) if themed else None
    warning = _colours().warning
    for segment in segments(text, flagged):
        _run(
            paragraph,
            segment.text,
            size,
            warning if segment.flagged else color,
            font,
            bold=segment.flagged or bold or segment.bold or (False if themed else None),
            italic=italic if themed else None,
            flag=segment.flagged,
        )
        if segment.closes:
            _run(paragraph, FLAG, _flag_size(size), warning, font, bold=False, italic=False)


_HEADING_FONT = "+mj-lt"
_BODY_FONT = "+mn-lt"
"""The Theme's major and minor fonts, by reference: the deck follows its Theme's fonts, and
follows a change of them in PowerPoint too."""


def _run(
    paragraph: _Paragraph,
    text: str,
    size: Pt | None,
    color: RGBColor | None,
    font: str | None,
    *,
    bold: bool | None,
    italic: bool | None,
    flag: bool = False,
) -> None:
    run = paragraph.add_run()
    run.text = text
    if size is not None:
        run.font.size = _scaled(size)
    run.font.bold = bold
    run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color
    if font is not None:
        run.font.name = font
    if flag:
        highlight = _xml(
            f'<a:highlight {nsdecls("a")}><a:srgbClr val="{_colours().flag_fill}"/></a:highlight>'
        )
        properties: Any = run._r.get_or_add_rPr()  # pyright: ignore[reportPrivateUsage]
        properties.find(qn("a:solidFill")).addnext(highlight)


def _scaled(size: Pt) -> Pt:
    """`size`, chosen for Calibri, in the Theme's fonts (`type_scale`), to the half point."""
    return Pt(round(size.pt * _style().type_scale * 2) / 2)


def _flag_size(size: Pt | None) -> Pt:
    """The ⚠ after a figure: small beside large type, so it never wraps onto a line of its own."""
    if size is None:
        return Pt(10)
    return Pt(min(size.pt, max(10, size.pt * 2 / 5)))


def _bullet(paragraph: _Paragraph, colour: RGBColor, *, space_after: int) -> None:
    """A round bullet hanging left of the paragraph's text."""
    paragraph.space_after = Pt(space_after)
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    properties.set("marL", str(Inches(0.35)))
    properties.set("indent", str(-Inches(0.35)))
    properties.append(_xml(f'<a:buClr {nsdecls("a")}><a:srgbClr val="{colour}"/></a:buClr>'))
    properties.append(_xml(f'<a:buFont {nsdecls("a")} typeface="Arial"/>'))
    properties.append(_xml(f'<a:buChar {nsdecls("a")} char="•"/>'))


def _shape(slide: PptxSlide, kind: MSO_SHAPE, box: _Box, colour: RGBColor) -> TextFrame:
    """A shape filled with `colour`, without an outline; the frame for its text."""
    shape = slide.shapes.add_shape(kind, *box.place)
    _solid(shape.fill, colour)
    shape.line.fill.background()
    return shape.text_frame


def _bar(slide: PptxSlide, box: _Box, colour: RGBColor) -> None:
    _shape(slide, MSO_SHAPE.RECTANGLE, box, colour)


def _card(slide: PptxSlide, box: _Box) -> None:
    """A soft panel with a teal edge along its top."""
    _bar(slide, box, _colours().band)
    _bar(slide, _Box(box.left, box.top, box.width, Inches(0.06)), _colours().accent)


def _disc(slide: PptxSlide, box: _Box, label: str, colour: RGBColor, size: Pt) -> None:
    frame = _shape(slide, MSO_SHAPE.OVAL, box, colour)
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Emu(0)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    _rich(paragraph, label, size=size, color=_on(colour), bold=True)


def _on(colour: RGBColor) -> RGBColor:
    """Text that reads on `colour`: the slides' own background or ink, else white or black."""
    colours = _colours()
    return max(
        (colours.background, colours.ink, WHITE, BLACK), key=lambda text: contrast(text, colour)
    )


def _solid(fill: Any, colour: RGBColor) -> None:
    fill.solid()
    fill.fore_color.rgb = colour


def _across(box: _Box, count: int) -> list[_Box]:
    """`count` boxes side by side across `box`, `_GAP` apart."""
    width = (box.width - _GAP * (count - 1)) // count
    return [_Box(box.left + at * (width + _GAP), box.top, width, box.height) for at in range(count)]


def _inset(box: _Box, by: int) -> _Box:
    return _Box(box.left + by, box.top + by, box.width - 2 * by, box.height - 2 * by)


def _fit(text: str, largest: int, long_from: int) -> Pt:
    """A headline's size: `largest` points, smaller once it runs to `long_from` characters."""
    return Pt(largest) if len(text) < long_from else Pt(largest * 4 // 5)


# A bold figure's characters are about this wide, in ems, digits and units averaged.
_FIGURE_EM = 0.6


def _figure_size(characters: int, width: int) -> Pt:
    """The largest type, up to 54 pt and never below 24, that keeps a key figure of
    `characters` on one line `width` EMU wide: a figure broken across lines reads as two."""
    # A text frame keeps its default 0.1 in inset either side.
    fits = Emu(width - Inches(0.2)).pt / (max(characters, 1) * _FIGURE_EM)
    return Pt(max(24, min(54, int(fits))))


def _list_size(points: Sequence[str], *, largest: int = 22) -> Pt:
    """Smaller type the more a list holds, never below 16 pt."""
    characters = sum(len(point) for point in points)
    if len(points) <= 4 and characters <= 240:
        return Pt(largest)
    return Pt(max(16, largest - 2 - characters // 200))


def _number(cell: str) -> float | None:
    figure = figure_of(cell) if cell else None
    return float(figure.value) if figure else None


def _xml(markup: str) -> Any:
    """An element python-pptx's API has no setter for, from its markup: its XML layer is
    untyped (lxml), so it is handled as Any here and nowhere else."""
    return cast(Any, parse_xml(markup))
