"""The DOCX laid out from a draft: who it's for, figures flagged where they stand, the Sources it
cites, the Internal warning and the AI note (ADR 0019, ticket 40)."""

from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from uuid import uuid4

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml.ns import qn
from docx.styles.style import ParagraphStyle
from docx.text.paragraph import Paragraph

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    Block,
    BlockKind,
    Draft,
    Length,
    Source,
    Version,
    VersionStatus,
)
from app.artifacts.blocks import TRANSCRIPT_SOURCE
from app.artifacts.docx import to_docx
from app.artifacts.house_style import AI_NOTE, INTERNAL_WARNING, SOURCES_HEADING
from app.artifacts.writer import file_name
from app.materials import Passage

REQUESTED_AT = datetime(2026, 12, 14, 10, 30, tzinfo=UTC)
SAID_FROM = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)
PRICING = Passage(uuid4(), "pricing.pdf", "page 3", "Enterprise: 40 lakh")


def artifact(*ticked: Source) -> Artifact:
    return Artifact(
        id=uuid4(),
        meeting_id=uuid4(),
        requested_by="Asha",
        request=ArtifactRequest(
            ArtifactKind.DOCUMENT,
            "A recap",
            Length.SHORT,
            frozenset(ticked or {Source.TRANSCRIPT}),
        ),
        created_at=REQUESTED_AT,
        versions=(Version(1, VersionStatus.WRITING, REQUESTED_AT),),
    )


def rendered(draft: Draft, *ticked: Source, meeting: str = "Acme Logistics") -> WordDocument:
    return Document(BytesIO(to_docx(artifact(*ticked), draft, meeting)))


def xml(owner: object) -> Any:
    """The OOXML behind a python-docx object, which python-docx leaves untyped."""
    return owner


def style_of(paragraph: Paragraph) -> str:
    assert paragraph.style is not None
    return paragraph.style.name or ""


def texts(document: WordDocument) -> list[str]:
    return [p.text for p in document.paragraphs if p.text]


def test_the_title_and_whom_it_was_prepared_for_come_first() -> None:
    document = rendered(Draft("Follow-up", (Block(kind=BlockKind.PARAGRAPH, text="Hi."),), ()))

    assert texts(document)[:3] == [
        "Follow-up",
        "Acme Logistics · Prepared by CoCall for Asha · 14-Dec-2026",
        "Hi.",
    ]
    assert texts(document)[-1] == AI_NOTE


def test_every_block_kind_is_laid_out() -> None:
    draft = Draft(
        "Follow-up",
        (
            Block(kind=BlockKind.HEADING, text="Pricing"),
            Block(kind=BlockKind.SUBHEADING, text="Enterprise"),
            Block(kind=BlockKind.BULLETS, items=("One", "Two")),
            Block(kind=BlockKind.TABLE, rows=(("Plan", "Price"), ("Pro", "₹8 lakh"))),
            Block(kind=BlockKind.PARAGRAPH, text="नमस्ते, धन्यवाद।"),
        ),
        (),
    )

    document = rendered(draft)

    styles = {p.text: p.style.name if p.style else None for p in document.paragraphs}
    assert styles["Pricing"] == "Heading 1"
    assert styles["Enterprise"] == "Heading 2"
    assert styles["One"] == styles["Two"] == "List Bullet"
    assert "नमस्ते, धन्यवाद।" in styles
    [table] = document.tables
    assert [[c.text for c in row.cells] for row in table.rows] == [
        ["Plan", "Price"],
        ["Pro", "₹8 lakh"],
    ]
    assert all(run.bold for run in table.rows[0].cells[0].paragraphs[0].runs if run.text)


def test_an_unsupported_figure_is_highlighted_where_it_stands_and_noted() -> None:
    draft = Draft(
        "Follow-up",
        (
            Block(
                kind=BlockKind.PARAGRAPH,
                text="A 15% uplift on ₹40 lakh.",
                unsupported=("15%",),
            ),
            Block(
                kind=BlockKind.TABLE,
                rows=(("Item", "Fee"), ("Support", "₹2 lakh")),
                unsupported=("₹2 lakh",),
            ),
        ),
        (),
    )

    document = rendered(draft)

    paragraph = next(p for p in document.paragraphs if p.text.startswith("A 15%"))
    highlighted = [
        r.text for r in paragraph.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW
    ]
    assert highlighted == ["15%"]
    assert paragraph.text == "A 15% ⚠ uplift on ₹40 lakh."
    cell = document.tables[0].rows[1].cells[1].paragraphs[0]
    assert [r.text for r in cell.runs if r.font.highlight_color] == ["₹2 lakh"]
    assert "⚠ Not found in the call or Materials: 15%" in texts(document)
    assert "⚠ Not found in the call or Materials: ₹2 lakh" in texts(document)


def test_a_flagged_figure_inside_a_larger_one_is_left_alone() -> None:
    text = "₹5 per call, ₹50 lakh in all."
    draft = Draft("Fees", (Block(kind=BlockKind.PARAGRAPH, text=text, unsupported=("₹5",)),), ())

    document = rendered(draft)

    [paragraph] = [p for p in document.paragraphs if p.text.startswith("₹5")]
    assert paragraph.text == "₹5 ⚠ per call, ₹50 lakh in all."


def test_the_internal_warning_appears_only_when_internal_materials_were_ticked() -> None:
    draft = Draft("Follow-up", (Block(kind=BlockKind.PARAGRAPH, text="Hi."),), ())

    assert INTERNAL_WARNING in texts(rendered(draft, Source.TRANSCRIPT, Source.INTERNAL))
    assert INTERNAL_WARNING not in texts(rendered(draft, Source.TRANSCRIPT, Source.SHAREABLE))


def test_sources_list_what_the_blocks_cite_and_the_transcripts_range() -> None:
    passages = (
        PRICING,
        Passage(PRICING.material_id, "pricing.pdf", "page 5", "Pro: 8 lakh"),
        Passage(uuid4(), "uncited.txt", "", "Never cited"),
        Passage(PRICING.material_id, "pricing.pdf", "page 3", "Again"),
        Passage(uuid4(), "notes.txt", "", "Whole file"),
    )
    draft = Draft(
        "Follow-up",
        (
            Block(kind=BlockKind.PARAGRAPH, text="Prices.", sources=("P1", "P2", "P4")),
            Block(kind=BlockKind.PARAGRAPH, text="As said.", sources=(TRANSCRIPT_SOURCE, "P5")),
        ),
        passages,
        said_from=SAID_FROM,
    )

    lines = texts(rendered(draft))

    sources = lines[lines.index(SOURCES_HEADING) + 1 : -1]
    assert sources == [
        "pricing.pdf, page 3 and page 5",
        "notes.txt",
        "The call's Transcript, 14-Dec-2026 03:00:00 PM to 14-Dec-2026 04:00:00 PM (IST)",
    ]


def test_nothing_cited_means_no_sources_section() -> None:
    draft = Draft("Follow-up", (Block(kind=BlockKind.PARAGRAPH, text="Hi."),), (PRICING,))

    assert SOURCES_HEADING not in texts(rendered(draft))


def test_the_file_is_named_for_the_meeting_the_title_and_the_day() -> None:
    assert (
        file_name("Acme Logistics", "Follow-up: Pricing & Next Steps", artifact())
        == "acme-logistics-follow-up-pricing-next-steps-14-Dec-2026.docx"
    )
    assert file_name("", "नमस्ते", artifact()) == "document-14-Dec-2026.docx"
    assert (
        file_name("Acme Logistics", "Follow-up for Acme Logistics", artifact())
        == "follow-up-for-acme-logistics-14-Dec-2026.docx"
    )


def test_the_layout_is_a4_with_justified_calibri_and_numbered_pages() -> None:
    document = rendered(
        Draft("Meeting Summary", (Block(kind=BlockKind.PARAGRAPH, text="Hi."),), ())
    )

    section = document.sections[0]
    width, height = section.page_width, section.page_height
    assert width is not None and height is not None
    assert (round(width.cm, 1), round(height.cm, 1)) == (21.0, 29.7)
    normal = document.styles["Normal"]
    assert isinstance(normal, ParagraphStyle)
    assert normal.font.name == "Calibri"
    assert xml(normal.paragraph_format).alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
    for footer in (section.footer, section.first_page_footer):
        fields = xml(footer._element).iter(qn("w:fldSimple"))  # pyright: ignore[reportPrivateUsage]
        instructions = [field.get(qn("w:instr")) for field in fields]
        assert instructions == ["PAGE", "NUMPAGES"]
        assert footer.paragraphs[0].text.startswith("Page ")
    assert section.header.paragraphs[0].text == "Meeting Summary"
    assert document.core_properties.title == "Meeting Summary"


def test_the_subtitle_follows_the_title() -> None:
    draft = Draft(
        "Meeting Summary",
        (Block(kind=BlockKind.PARAGRAPH, text="Hi."),),
        (),
        subtitle="Acme Logistics and Northwind, 14 December 2026",
    )

    title, subtitle = rendered(draft).paragraphs[:2]

    assert (style_of(title), title.text) == ("Title", "Meeting Summary")
    assert (style_of(subtitle), subtitle.text) == ("Subtitle", draft.subtitle)


def test_each_numbered_list_counts_from_one() -> None:
    draft = Draft(
        "Plan",
        (
            Block(kind=BlockKind.NUMBERED, items=("One", "Two")),
            Block(kind=BlockKind.PARAGRAPH, text="Then."),
            Block(kind=BlockKind.NUMBERED, items=("Again",)),
        ),
        (),
    )

    document = rendered(draft)

    numbered = [p for p in document.paragraphs if style_of(p) == "List Number"]
    lists: list[int] = [xml(p._p).pPr.numPr.numId.val for p in numbered]  # pyright: ignore[reportPrivateUsage]
    assert [p.text for p in numbered] == ["One", "Two", "Again"]
    assert lists[0] == lists[1] != lists[2]
    numbering = xml(document.part.numbering_part.element)
    for num_id in {lists[0], lists[2]}:
        [num] = [n for n in numbering.num_lst if n.numId == num_id]
        assert xml(num).lvlOverride_lst[0].startOverride.val == 1


def test_double_asterisks_mark_bold_and_never_show() -> None:
    draft = Draft(
        "Plan",
        (Block(kind=BlockKind.BULLETS, items=("**Acme:** Send the fleet count.",)),),
        (),
    )

    [item] = [p for p in rendered(draft).paragraphs if style_of(p) == "List Bullet"]

    assert item.text == "Acme: Send the fleet count."
    assert [(r.text, bool(r.bold)) for r in item.runs if r.text] == [
        ("Acme:", True),
        (" Send the fleet count.", False),
    ]


def test_a_tables_header_repeats_on_each_page_and_its_figures_align_right() -> None:
    draft = Draft(
        "Pricing",
        (Block(kind=BlockKind.TABLE, rows=(("Plan", "Price"), ("Pro", "₹8 lakh"))),),
        (),
    )

    [table] = rendered(draft).tables

    assert xml(table.rows[0]._tr).trPr.find(qn("w:tblHeader")) is not None  # pyright: ignore[reportPrivateUsage]
    assert table.cell(1, 0).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert table.cell(1, 1).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT


def test_a_figure_that_bold_marks_split_is_still_highlighted() -> None:
    block = Block(kind=BlockKind.PARAGRAPH, text="Pay **₹40** lakh now.", unsupported=("₹40 lakh",))

    document = rendered(Draft("Follow-up", (block,), ()))

    highlighted = [
        run.text
        for p in document.paragraphs
        for run in p.runs
        if run.font.highlight_color == WD_COLOR_INDEX.YELLOW
    ]
    assert "".join(highlighted) == "₹40 lakh"


def test_a_figure_in_the_title_is_highlighted_and_noted() -> None:
    draft = Draft("The ₹50 Lakh Proposal", (), (), unsupported_in_heading=("₹50 Lakh",))

    document = rendered(draft)

    title = document.paragraphs[0]
    assert [r.text for r in title.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW] == [
        "₹50 Lakh"
    ]
    assert any(t.startswith("⚠ Not found") and "₹50 Lakh" in t for t in texts(document))
