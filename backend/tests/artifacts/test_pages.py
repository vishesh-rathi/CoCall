"""The pages a draft fills laid out, which the Length the requester picked caps (ADR 0019)."""

from app.artifacts import Block, BlockKind
from app.artifacts.pages import CHARS_PER_LINE, LINES_PER_PAGE, estimated_pages


def paragraph(lines: int) -> Block:
    return Block(kind=BlockKind.PARAGRAPH, text="x" * CHARS_PER_LINE * lines)


def test_a_short_note_fills_a_fraction_of_a_page() -> None:
    assert estimated_pages("Meeting Summary", "", [paragraph(3)]) < 0.25


def test_pages_grow_with_the_text() -> None:
    one = estimated_pages("Summary", "", [paragraph(LINES_PER_PAGE)])
    two = estimated_pages("Summary", "", [paragraph(LINES_PER_PAGE)] * 2)
    assert 1 < one < two
    assert two - one > 0.95


def test_the_title_block_warning_notes_and_sources_take_room() -> None:
    bare = estimated_pages("Summary", "", [paragraph(5)])
    flagged = Block(kind=BlockKind.PARAGRAPH, text="x", unsupported=("₹5",))
    full = estimated_pages(
        "Summary", "Acme and Northwind", [paragraph(5), flagged], warning=True, source_lines=3
    )
    assert full - bare > 8 / LINES_PER_PAGE


def test_a_wide_tables_long_cells_wrap_onto_more_lines() -> None:
    narrow = Block(kind=BlockKind.TABLE, rows=(("A", "B"), ("x" * 30, "y")))
    wide = Block(kind=BlockKind.TABLE, rows=(("A", "B", "C", "D", "E"), ("x" * 30,) * 5))
    assert estimated_pages("T", "", [wide]) > estimated_pages("T", "", [narrow])


def test_bold_markers_take_no_room() -> None:
    marked = Block(kind=BlockKind.PARAGRAPH, text="**" + "x" * (CHARS_PER_LINE - 2) + "**")
    assert estimated_pages("T", "", [marked]) == estimated_pages("T", "", [paragraph(1)])
