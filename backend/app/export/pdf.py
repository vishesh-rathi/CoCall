"""PDF with embedded Noto fonts, shaped by HarfBuzz so Indic scripts render correctly."""

import logging
import unicodedata
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import TTFFont

from app.export.document import (
    NOTHING_SAID,
    TITLE,
    TRANSLATION_LABEL,
    ShownUtterance,
    detail_rows,
    transcript_sections,
)
from app.export.model import TranscriptExport

_FONTS = Path(__file__).parent / "fonts"
_SANS = "NotoSans"
_FALLBACKS = sorted(_FONTS.glob("NotoSans?*-Regular.ttf"))
"""Every other bundled script (NotoSansDevanagari-Regular.ttf, ...): a glyph Noto Sans lacks is
drawn from these. Supporting a new script means adding its Noto font, nothing else."""

_MISSING = "\ufffd"
"""Drawn for a character no bundled font has (Chinese, an emoji): seen to be missing, where
fpdf2 would leave nothing."""

log = logging.getLogger(__name__)

_INK = (17, 24, 39)
_MUTED = (107, 114, 128)
_ACCENT = (24, 24, 27)
_RULE = (229, 231, 235)
_MARGIN_MM = 18
_LABEL_MM = 34
_TIME_MM = 40
"""Room for the widest IST time, such as 28-Nov-2026 08:58:58 PM, and a gap."""
_BODY_PT = 10.5
_LINE_MM = 5.4


class _Document(FPDF):
    def __init__(self) -> None:
        super().__init__(format="A4")
        self.set_margins(_MARGIN_MM, _MARGIN_MM)
        self.set_auto_page_break(auto=True, margin=_MARGIN_MM)
        self.add_font(_SANS, "", _FONTS / "NotoSans-Regular.ttf")
        self.add_font(_SANS, "B", _FONTS / "NotoSans-Bold.ttf")
        self.add_font(_SANS, "I", _FONTS / "NotoSans-Italic.ttf")
        for font in _FALLBACKS:
            self.add_font(font.stem, "", font)
        # Bold or italic text in these scripts falls back to the regular face, not to nothing.
        self.set_fallback_fonts([font.stem for font in _FALLBACKS], exact_match=False)
        self.set_text_shaping(True)
        self.set_title(TITLE)
        self._glyphs = self._drawn_in_every_face()
        self.missing = 0
        """Characters drawn as `_MISSING` so far."""

    def drawable(self, text: str) -> str:
        """`text` with each character no font has as `_MISSING`; one that only joins or styles
        its neighbours goes with them."""
        drawn: list[str] = []
        for character in text:
            if ord(character) in self._glyphs or character.isspace():
                drawn.append(character)
            elif unicodedata.category(character) not in {"Cf", "Mn", "Me", "Sk"}:
                drawn.append(_MISSING)
                self.missing += 1
        return "".join(drawn)

    def _drawn_in_every_face(self) -> set[int]:
        """The characters that Noto Sans has in each of its faces, or a fallback has."""
        faces = [self._characters(_SANS, emphasis) for emphasis in ("", "B", "I")]
        fallbacks = [self._characters(font.stem) for font in _FALLBACKS]
        return (faces[0] & faces[1] & faces[2]).union(*fallbacks)

    def _characters(self, family: str, emphasis: str = "") -> set[int]:
        font = self.fonts[family.lower() + emphasis]
        assert isinstance(font, TTFFont), "every font here is a bundled TrueType file"
        return set(font.cmap)

    def footer(self) -> None:
        self.set_y(-12)
        self.style(8, _MUTED)
        self.cell(0, 4, TITLE)
        self.cell(0, 4, f"Page {self.page_no()} of {{nb}}", align="R")

    def style(self, size: float, color: tuple[int, int, int], emphasis: str = "") -> None:
        self.set_font(_SANS, emphasis, size)
        self.set_text_color(*color)


def to_pdf(export: TranscriptExport) -> bytes:
    pdf = _Document()
    pdf.add_page()
    _title(pdf)
    _details(pdf, detail_rows(export))
    for number, section in enumerate(transcript_sections(export)):
        if number > 0:
            pdf.add_page()
        _heading(pdf, section.heading)
        for turn in section.turns:
            _speaker(pdf, turn.speaker)
            for utterance in turn.utterances:
                _utterance(pdf, utterance)
        if not section.turns:
            pdf.style(_BODY_PT, _MUTED)
            pdf.multi_cell(0, _LINE_MM, NOTHING_SAID, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if pdf.missing:
        log.warning("An export has %d characters no bundled font can draw", pdf.missing)
    return bytes(pdf.output())


def _title(pdf: _Document) -> None:
    pdf.style(22, _INK, "B")
    pdf.cell(0, 12, TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    _rule(pdf, _ACCENT, width=0.8)
    pdf.ln(4)


def _details(pdf: _Document, rows: list[tuple[str, str]]) -> None:
    for label, value in rows:
        pdf.style(9, _MUTED, "B")
        pdf.cell(_LABEL_MM, _LINE_MM, label.upper())
        pdf.style(10, _INK)
        pdf.multi_cell(
            0, _LINE_MM, pdf.drawable(value), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
        pdf.ln(0.8)
    pdf.ln(4)


def _heading(pdf: _Document, text: str) -> None:
    pdf.style(14, _INK, "B")
    pdf.cell(0, 8, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    _rule(pdf, _RULE, width=0.3)
    pdf.ln(2)


def _speaker(pdf: _Document, name: str) -> None:
    # Keep the name on the same page as at least its first Utterance.
    if pdf.will_page_break(4 + 2 * _LINE_MM + 2):
        pdf.add_page()
    pdf.ln(3)
    pdf.style(11, _ACCENT, "B")
    pdf.cell(0, 6, pdf.drawable(name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(0.5)


def _utterance(pdf: _Document, utterance: ShownUtterance) -> None:
    if pdf.will_page_break(_LINE_MM):
        pdf.add_page()
    pdf.style(8.5, _MUTED)
    pdf.cell(_TIME_MM, _LINE_MM, utterance.time)
    pdf.style(_BODY_PT, _INK)
    said = pdf.drawable(utterance.text)
    pdf.multi_cell(0, _LINE_MM, said, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if utterance.translation is not None:
        pdf.set_x(pdf.l_margin + _TIME_MM)
        pdf.style(9.5, _MUTED, "I")
        text = f"{TRANSLATION_LABEL} {pdf.drawable(utterance.translation)}"
        pdf.multi_cell(0, _LINE_MM, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1.6)


def _rule(pdf: _Document, color: tuple[int, int, int], width: float) -> None:
    pdf.set_draw_color(*color)
    pdf.set_line_width(width)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
