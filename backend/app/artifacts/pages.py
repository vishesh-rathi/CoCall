"""How many A4 pages a draft fills once `artifacts.docx` lays it out: the Length the requester
picks is a ceiling, never a target (ADR 0019).

An estimate from the layout's own measures (11 pt body, 2.54 cm margins), deliberately erring
long: a document judged to fit may come out a little shorter than its pages, never longer.
"""

import math
from collections.abc import Sequence

from app.artifacts.blocks import Block, BlockKind

CHARS_PER_LINE = 86
"""Body text across the 15.9 cm between the margins, at 11 pt."""
LINES_PER_PAGE = 45
"""Body lines between the margins and above the footer, at 1.15 line spacing."""


def estimated_pages(
    title: str,
    subtitle: str,
    blocks: Sequence[Block],
    *,
    warning: bool = False,
    source_lines: int = 0,
    heading_note: bool = False,
) -> float:
    """Pages the document fills: the title block, `blocks` with a note under each one that has
    Unsupported Figures, the Sources section's `source_lines`, and the closing AI note."""
    lines = _lines(title, 38) * 2.1 + 1.2  # Title at 24 pt, then the byline.
    if subtitle:
        lines += _lines(subtitle, 70) * 1.2
    lines += 1.5  # The rule under the title block and the space after it.
    if warning:
        lines += 1.3
    if heading_note:
        lines += 1.2
    for block in blocks:
        lines += _block_lines(block)
        if block.unsupported:
            lines += 1.2
    if source_lines:
        lines += 2.6 + source_lines * 1.15
    lines += 2.5  # The AI note.
    return lines / LINES_PER_PAGE


def _block_lines(block: Block) -> float:
    match block.kind:
        case BlockKind.HEADING:
            return _lines(block.text, 62) * 1.3 + 1.6
        case BlockKind.SUBHEADING:
            return _lines(block.text, 74) * 1.1 + 1.1
        case BlockKind.PARAGRAPH:
            return _lines(block.text, CHARS_PER_LINE) + 0.4
        case BlockKind.BULLETS | BlockKind.NUMBERED:
            return sum(_lines(item, CHARS_PER_LINE - 6) + 0.25 for item in block.items) + 0.4
        case BlockKind.TABLE | BlockKind.SHEET:
            return _table_lines(block.rows)
        case BlockKind.SLIDE:
            raise ValueError("A document holds no slides: a Deck has no pages")


def _table_lines(rows: Sequence[Sequence[str]]) -> float:
    if not rows:
        return 0
    # 10 pt in the cells: more characters to a line, less each cell's padding.
    per_cell = max(8, int(CHARS_PER_LINE * 1.1 / len(rows[0])) - 3)
    height = sum(max(_lines(cell, per_cell) for cell in row) * 0.9 + 0.55 for row in rows)
    return height + 0.8


def _lines(text: str, per_line: int) -> int:
    """Lines `text` wraps to, without the ** that mark bold."""
    return max(1, math.ceil(len(text.replace("**", "")) / per_line))
