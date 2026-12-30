from io import BytesIO

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt, RGBColor
from docx.table import _Cell  # pyright: ignore[reportPrivateUsage]
from docx.text.paragraph import Paragraph

from app.export.document import (
    NOTHING_SAID,
    TITLE,
    TRANSLATION_LABEL,
    ShownUtterance,
    detail_rows,
    transcript_sections,
)
from app.export.model import TranscriptExport

_ACCENT = RGBColor(0x18, 0x18, 0x1B)
_MUTED = RGBColor(0x6B, 0x72, 0x80)
_TIME_COLUMN = Cm(4.3)
"""Room for the widest IST time, such as 28-Nov-2026 08:58:58 PM, and a gap: each utterance's
text hangs beside it."""


def to_docx(export: TranscriptExport) -> bytes:
    document = Document()
    document.add_heading(TITLE, level=0)
    _add_details(document, detail_rows(export))
    for number, section in enumerate(transcript_sections(export)):
        heading = document.add_heading(section.heading, level=1)
        heading.paragraph_format.page_break_before = number > 0
        for turn in section.turns:
            speaker = document.add_paragraph()
            speaker.paragraph_format.space_before = Pt(12)
            speaker.paragraph_format.keep_with_next = True
            run = speaker.add_run(turn.speaker)
            run.bold, run.font.color.rgb = True, _ACCENT
            for utterance in turn.utterances:
                _add_utterance(document, utterance)
        if not section.turns:
            document.add_paragraph(NOTHING_SAID)
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def _add_details(document: WordDocument, rows: list[tuple[str, str]]) -> None:
    table = document.add_table(rows=0, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    for label, value in rows:
        cells = table.add_row().cells
        _write(cells[0], label, bold=True, color=_MUTED)
        _write(cells[1], value)
        cells[0].width, cells[1].width = Cm(3.5), Cm(13)


def _write(cell: _Cell, text: str, *, bold: bool = False, color: RGBColor | None = None) -> None:
    run = cell.paragraphs[0].add_run(text)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def _add_utterance(document: WordDocument, utterance: ShownUtterance) -> None:
    paragraph = _hanging(document.add_paragraph())
    time = paragraph.add_run(f"{utterance.time}\t")
    time.font.size, time.font.color.rgb = Pt(9), _MUTED
    paragraph.add_run(utterance.text)
    if utterance.translation is not None:
        translation = document.add_paragraph()
        translation.paragraph_format.left_indent = _TIME_COLUMN
        label = translation.add_run(f"{TRANSLATION_LABEL} ")
        label.italic, label.font.color.rgb = True, _MUTED
        text = translation.add_run(utterance.translation)
        text.italic = True


def _hanging(paragraph: Paragraph) -> Paragraph:
    form = paragraph.paragraph_format
    form.left_indent, form.first_line_indent = _TIME_COLUMN, -_TIME_COLUMN
    form.space_after = Pt(4)
    # python-docx leaves `position` untyped.
    form.tab_stops.add_tab_stop(_TIME_COLUMN)  # pyright: ignore[reportUnknownMemberType]
    return paragraph
