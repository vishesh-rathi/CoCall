"""A drafted document as a DOCX laid out like a professional report (ADR 0019):

- A4 with 2.54 cm margins; Calibri throughout; justified body text at 11 pt and 1.15 spacing;
  a clear scale of sizes and weights from title to table cell;
- the title, its subtitle, then the meeting, who it was prepared for and the day, ruled off;
- "Includes Internal Materials — review before sharing" when they were ticked;
- the blocks: headings, paragraphs, bulleted and numbered lists (each numbered list from 1),
  tables with a shaded header row repeated on every page; each Unsupported Figure highlighted
  where it stands, with a note under its block;
- Sources: the Materials and places the blocks cite, and the Transcript's time range;
- the AI note every export carries (ADR 0016);
- the title in the header from page 2, and "Page n of N" in every footer.

`artifacts.pages` estimates the pages this layout fills: change its measures with these.
"""

from collections.abc import Iterable
from io import BytesIO
from typing import Any

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from docx.styles.style import ParagraphStyle
from docx.table import Table, _Cell  # pyright: ignore[reportPrivateUsage]
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from app.artifacts.blocks import BOLD, TRANSCRIPT_SOURCE, Block, BlockKind, cited_passages
from app.artifacts.drafting import Draft
from app.artifacts.figures import figure_of, finder
from app.artifacts.model import Artifact, Source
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

_INK = RGBColor(0x1F, 0x23, 0x2B)
_ACCENT = RGBColor(0x1F, 0x3A, 0x5F)
_MUTED = RGBColor(0x5B, 0x64, 0x72)
_WARNING = RGBColor(0xB4, 0x53, 0x09)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_RULE = "C9D2DE"
_HEADER_FILL = "1F3A5F"
_BAND_FILL = "F3F6FA"


def to_docx(artifact: Artifact, draft: Draft, meeting: str) -> bytes:
    document = Document()
    _styles(document)
    _page(document, draft.title)
    document.core_properties.title = draft.title
    document.core_properties.subject = meeting
    document.core_properties.author = "CoCall"

    document.add_paragraph(draft.title, style="Title")
    if draft.subtitle:
        document.add_paragraph(draft.subtitle, style="Subtitle")
    _rule(_note(document, byline(artifact, meeting, draft), _MUTED, italic=False), "bottom")
    if Source.INTERNAL in artifact.request.sources:
        _note(document, INTERNAL_WARNING, _WARNING, bold=True)
    for block in draft.blocks:
        _add(document, block)
        if block.unsupported:
            _note(document, UNSUPPORTED_NOTE + ", ".join(block.unsupported), _WARNING)
    if lines := source_lines(artifact, draft):
        document.add_paragraph(SOURCES_HEADING, style="Heading 2")
        for line in lines:
            source = document.add_paragraph(style="List Bullet")
            source.alignment = WD_ALIGN_PARAGRAPH.LEFT
            _run(source, line, size=Pt(9.5), color=_MUTED)
    _rule(_note(document, AI_NOTE, _MUTED), "top")
    out = BytesIO()
    document.save(out)
    return out.getvalue()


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


def _add(document: WordDocument, block: Block) -> None:
    match block.kind:
        case BlockKind.HEADING:
            document.add_paragraph(block.text, style="Heading 1")
        case BlockKind.SUBHEADING:
            document.add_paragraph(block.text, style="Heading 2")
        case BlockKind.PARAGRAPH:
            _rich(document.add_paragraph(), block.text, block.unsupported)
        case BlockKind.BULLETS:
            for item in block.items:
                _rich(document.add_paragraph(style="List Bullet"), item, block.unsupported)
        case BlockKind.NUMBERED:
            numbering: int | None = None
            for item in block.items:
                paragraph = document.add_paragraph(style="List Number")
                numbering = _number_from_one(document, paragraph, numbering)
                _rich(paragraph, item, block.unsupported)
        case BlockKind.TABLE | BlockKind.SHEET:
            _table(document, block)
        case BlockKind.SLIDE:
            raise ValueError("A document holds no slides: a Deck is laid out by artifacts.pptx")


def _table(document: WordDocument, block: Block) -> None:
    if not block.rows:
        return
    table = document.add_table(rows=len(block.rows), cols=len(block.rows[0]))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _borders(table)
    _repeat_as_header(table)
    for r, row in enumerate(block.rows):
        header = r == 0
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            if header:
                _shade(cell, _HEADER_FILL)
            elif r % 2 == 0:
                _shade(cell, _BAND_FILL)
            paragraph = cell.paragraphs[0]
            spacing = paragraph.paragraph_format
            spacing.space_before, spacing.space_after, spacing.line_spacing = Pt(3), Pt(3), 1.0
            numeric = not header and c > 0 and figure_of(value.replace(BOLD, "")) is not None
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if numeric else WD_ALIGN_PARAGRAPH.LEFT
            _rich(
                paragraph,
                value,
                block.unsupported,
                bold=header,
                size=Pt(10),
                color=_WHITE if header else None,
            )
    document.add_paragraph().paragraph_format.space_after = Pt(2)


def _rich(
    paragraph: Paragraph,
    text: str,
    figures: Iterable[str],
    *,
    bold: bool = False,
    size: Pt | None = None,
    color: RGBColor | None = None,
) -> None:
    """`text` as runs: what **marks** bold, and each of `figures` highlighted where it stands
    with a ⚠ after it."""
    pattern = finder(figures)
    for n, part in enumerate(text.split(BOLD)):
        strong = bold or n % 2 == 1
        at = 0
        for match in pattern.finditer(part) if pattern else ():
            _run(paragraph, part[at : match.start()], bold=strong, size=size, color=color)
            figure = _run(paragraph, match.group(), bold=strong, size=size, color=_INK)
            figure.font.highlight_color = WD_COLOR_INDEX.YELLOW
            _run(paragraph, FLAG, size=Pt(8), color=_WARNING)
            at = match.end()
        _run(paragraph, part[at:], bold=strong, size=size, color=color)


def _run(
    paragraph: Paragraph,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    size: Pt | None = None,
    color: RGBColor | None = None,
) -> Run:
    run = paragraph.add_run(text)
    if bold:
        run.bold = True
    if italic:
        run.italic = True
    if size is not None:
        run.font.size = size
    if color is not None:
        run.font.color.rgb = color
    return run


def _note(
    document: WordDocument,
    text: str,
    color: RGBColor,
    *,
    bold: bool = False,
    italic: bool = True,
) -> Paragraph:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _run(paragraph, text, bold=bold, italic=italic and not bold, size=Pt(9), color=color)
    return paragraph


def _page(document: WordDocument, title: str) -> None:
    """A4, 2.54 cm margins; the title in the header from page 2, "Page n of N" in the footer."""
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.54)
    section.top_margin = section.bottom_margin = Cm(2.54)
    section.header_distance = section.footer_distance = Cm(1.25)
    section.different_first_page_header_footer = True
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(header, title, size=Pt(8.5), color=_MUTED)
    for footer in (section.footer, section.first_page_footer):
        _page_numbers(footer.paragraphs[0])


def _page_numbers(paragraph: Paragraph) -> None:
    """ "Page n of N", the numbers as fields Word fills in."""
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(paragraph, "Page ", size=Pt(8.5), color=_MUTED)
    _field(paragraph, "PAGE")
    _run(paragraph, " of ", size=Pt(8.5), color=_MUTED)
    _field(paragraph, "NUMPAGES")


def _field(paragraph: Paragraph, instruction: str) -> None:
    field = _xml("w:fldSimple", instr=instruction)
    _element(paragraph._p).append(field)  # pyright: ignore[reportPrivateUsage]
    shown = Run(_xml("w:r"), paragraph)
    field.append(_element(shown._r))  # pyright: ignore[reportPrivateUsage]
    shown.text = "1"
    shown.font.size, shown.font.color.rgb = Pt(8.5), _MUTED


def _styles(document: WordDocument) -> None:
    """The type scale: Calibri everywhere, so no theme font stands in."""
    normal = _style(document, "Normal", size=11, color=_INK)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)
    title = _style(document, "Title", size=24, color=_ACCENT, bold=True)
    title.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title.paragraph_format.space_after = Pt(4)
    _clear_border(title)
    subtitle = _style(document, "Subtitle", size=13, color=_MUTED, italic=False)
    subtitle.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    subtitle.paragraph_format.space_after = Pt(6)
    for name, size, before, after, color in (
        ("Heading 1", 15, 18, 6, _ACCENT),
        ("Heading 2", 12.5, 12, 4, _INK),
    ):
        heading = _style(document, name, size=size, color=color, bold=True, italic=False)
        heading.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        heading.paragraph_format.space_before = Pt(before)
        heading.paragraph_format.space_after = Pt(after)
        heading.paragraph_format.keep_with_next = True
    for name in ("List Bullet", "List Number"):
        listed = _style(document, name, size=11, color=_INK)
        listed.paragraph_format.space_after = Pt(3)
        listed.paragraph_format.line_spacing = 1.15


def _style(
    document: WordDocument,
    name: str,
    *,
    size: float,
    color: RGBColor,
    bold: bool | None = None,
    italic: bool | None = None,
) -> ParagraphStyle:
    style = document.styles[name]
    assert isinstance(style, ParagraphStyle)
    style.font.name = FONT
    style.font.size = Pt(size)
    style.font.color.rgb = color
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    fonts = _element(style.element).get_or_add_rPr().get_or_add_rFonts()
    for theme in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        fonts.attrib.pop(qn(theme), None)
    for script in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(script), FONT)
    return style


def _number_from_one(document: WordDocument, paragraph: Paragraph, numbering: int | None) -> int:
    """Puts `paragraph` in list `numbering`, or in a new list counting from 1 if None: each
    numbered block starts again from 1 rather than going on from the last."""
    if numbering is None:
        definitions = _element(document.part.numbering_part.numbering_definitions._numbering)  # pyright: ignore[reportPrivateUsage]
        used = _element(document.styles["List Number"].element).pPr.numPr.numId.val
        abstract = definitions.num_having_numId(used).abstractNumId.val
        num = definitions.add_num(abstract)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
        numbering = int(num.numId)
    properties = _element(paragraph._p).get_or_add_pPr().get_or_add_numPr()  # pyright: ignore[reportPrivateUsage]
    properties.get_or_add_ilvl().val = 0
    properties.get_or_add_numId().val = numbering
    return numbering


def _borders(table: Table) -> None:
    """Thin, light rules between every cell, room inside them, and the full text width."""
    properties = _element(table._tbl).tblPr  # pyright: ignore[reportPrivateUsage]
    borders = _xml("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_line(edge, size=4, space=0))
    properties.append(borders)
    margins = _xml("w:tblCellMar")
    for edge in ("left", "right"):
        margins.append(_xml(f"w:{edge}", w="100", type="dxa"))
    properties.append(margins)
    width = properties.find(qn("w:tblW"))
    if width is None:
        width = _xml("w:tblW")
        properties.append(width)
    width.set(qn("w:type"), "pct")
    width.set(qn("w:w"), "5000")  # Fiftieths of a percent: the full width between the margins.


def _repeat_as_header(table: Table) -> None:
    """The first row again at the top of every page the table runs onto."""
    properties = _element(table.rows[0]._tr).get_or_add_trPr()  # pyright: ignore[reportPrivateUsage]
    properties.append(_xml("w:tblHeader", val="true"))


def _shade(cell: _Cell, fill: str) -> None:
    shading = _xml("w:shd", val="clear", color="auto", fill=fill)
    _element(cell._tc).get_or_add_tcPr().append(shading)  # pyright: ignore[reportPrivateUsage]


def _rule(paragraph: Paragraph, edge: str) -> None:
    """A light rule under the title block or over the closing note, with room beyond it."""
    borders = _xml("w:pBdr")
    borders.append(_line(edge, size=6, space=6))
    _element(paragraph._p).get_or_add_pPr().append(borders)  # pyright: ignore[reportPrivateUsage]
    if edge == "bottom":
        paragraph.paragraph_format.space_after = Pt(14)
    else:
        paragraph.paragraph_format.space_before = Pt(18)


def _line(edge: str, *, size: int, space: int) -> Any:
    return _xml(f"w:{edge}", val="single", sz=str(size), space=str(space), color=_RULE)


def _clear_border(style: ParagraphStyle) -> None:
    properties = _element(style.element).pPr
    if properties is not None:
        for border in properties.findall(qn("w:pBdr")):
            properties.remove(border)


def _xml(tag: str, **attributes: str) -> Any:
    """A bare OOXML element with its `w:` attributes: python-docx's XML layer is untyped (lxml),
    so it is handled as Any here and nowhere else."""
    made: Any = parse_xml(f"<{tag} {nsdecls('w')}/>")
    for name, value in attributes.items():
        made.set(qn(f"w:{name}"), value)
    return made


def _element(owner: object) -> Any:
    """The OOXML element behind a python-docx object, as `_xml` hands them out."""
    return owner


def _joined(places: list[str]) -> str:
    return places[0] if len(places) == 1 else f"{', '.join(places[:-1])} and {places[-1]}"
