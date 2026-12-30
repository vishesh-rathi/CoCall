"""The PPTX laid out from a drafted Deck: a Title slide, each slide in its layout with nothing
dropped, figures flagged where they stand, editable charts, speaker notes, the Sources slide and
the AI note (ADR 0021, ticket 47)."""

from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.presentation import Presentation as PresentationFile
from pptx.slide import Slide as PptxSlide

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    Block,
    BlockKind,
    ChartKind,
    Draft,
    KeyFigure,
    Length,
    Slide,
    SlideLayout,
    Source,
    Version,
    VersionStatus,
)
from app.artifacts.blocks import TRANSCRIPT_SOURCE
from app.artifacts.house_style import AI_NOTE, INTERNAL_WARNING, UNSUPPORTED_NOTE
from app.artifacts.pptx import CONTINUED, NOT_COVERED, pages_of, to_pptx
from app.artifacts.themes import DeckTemplate, open_template, palette_of, preset_template
from app.materials import Passage
from tests.artifacts.decks import chart_plot, runs, texts, untyped
from tests.artifacts.templates import template as theme_template

REQUESTED_AT = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)
SAID_FROM = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)
PRICING = Passage(uuid4(), "pricing.pdf", "page 3", "Enterprise: 40 lakh")
TITLE = "Fleet Telematics Proposal for Acme"


def artifact(*ticked: Source) -> Artifact:
    return Artifact(
        id=uuid4(),
        meeting_id=uuid4(),
        requested_by="Asha",
        request=ArtifactRequest(
            ArtifactKind.DECK, "A deck", Length.SHORT, frozenset(ticked or {Source.TRANSCRIPT})
        ),
        created_at=REQUESTED_AT,
        versions=(Version(1, VersionStatus.WRITING, REQUESTED_AT),),
    )


def block(slide: Slide, *, unsupported: tuple[str, ...] = ()) -> Block:
    return Block(
        kind=BlockKind.SLIDE,
        text=slide.title,
        slide=slide,
        sources=(TRANSCRIPT_SOURCE, "P1"),
        unsupported=unsupported,
    )


def draft(*blocks: Block) -> Draft:
    return Draft(TITLE, blocks, (PRICING,), said_from=SAID_FROM, subtitle="Acme and Northwind")


def rendered(deck: Draft, *ticked: Source) -> PresentationFile:
    return Presentation(BytesIO(to_pptx(artifact(*ticked), deck, "Acme weekly")))


def bullets(points: int) -> Slide:
    return Slide(
        layout=SlideLayout.BULLETS,
        title="Why Telematics",
        lead="Six weeks to onboard today",
        points=tuple(f"Point {n}" for n in range(points)),
        notes="Say why.",
    )


def test_the_title_slide_names_the_deck_and_who_it_was_prepared_for() -> None:
    deck = rendered(draft(block(bullets(2))), Source.TRANSCRIPT, Source.INTERNAL)

    title = texts(deck.slides[0])
    assert TITLE in title
    assert "Acme and Northwind" in title
    assert "Acme weekly · Prepared by CoCall for Asha · 18-Dec-2026" in title
    assert INTERNAL_WARNING in title
    assert deck.core_properties.title == TITLE
    shape = untyped(deck)
    assert round(shape.slide_width / shape.slide_height, 2) == 1.78


def test_the_internal_warning_shows_only_when_internal_was_ticked() -> None:
    deck = rendered(draft(block(bullets(2))))

    assert INTERNAL_WARNING not in texts(deck.slides[0])


def test_a_list_too_long_for_one_slide_carries_on_without_dropping_a_point() -> None:
    deck = rendered(draft(block(bullets(8))))

    first, second = deck.slides[1], deck.slides[2]
    assert "Why Telematics" in texts(first)
    assert f"Why Telematics{CONTINUED}" in texts(second)
    shown = "\n".join(texts(first) + texts(second))
    assert all(f"Point {n}" in shown for n in range(8))
    assert "Six weeks to onboard today" not in texts(second)


def test_a_long_table_repeats_its_header_on_the_slide_it_carries_on_to() -> None:
    rows = (("Plan", "Price"), *((f"Plan {n}", "₹40 lakh") for n in range(10)))
    table = Slide(layout=SlideLayout.TABLE, title="Pricing", rows=rows)

    pages = pages_of(block(table))

    assert [len(page.slide.rows) for page in pages] == [8, 4]
    assert all(page.slide.rows[0] == ("Plan", "Price") for page in pages)


def test_an_unsupported_figure_is_highlighted_where_it_stands_and_noted() -> None:
    figures = Slide(
        layout=SlideLayout.KEY_FIGURES,
        title="The Deal in Numbers",
        figures=(
            KeyFigure(value="₹45 lakh", label="Renewal"),
            KeyFigure(value="20", label="Seats"),
        ),
    )

    deck = rendered(draft(block(figures, unsupported=("₹45 lakh",))))

    slide = deck.slides[1]
    flagged = [run for run in runs(slide) if run.text == "₹45 lakh"]
    assert flagged and flagged[0]._r.find(".//" + qn("a:highlight")) is not None
    assert f"{UNSUPPORTED_NOTE}₹45 lakh" in texts(slide)
    assert slide.notes_slide.notes_text_frame is not None
    assert "₹45 lakh" in slide.notes_slide.notes_text_frame.text


def test_key_figures_are_sized_to_stay_on_one_line_however_many_cards_share_the_row() -> None:
    four = Slide(
        layout=SlideLayout.KEY_FIGURES,
        title="Konkan Carriers' Results",
        figures=tuple(
            KeyFigure(value=value, label="Year one")
            for value in ("8.1%", "64%", "12 days", "14.2 crore")
        ),
    )
    two = four.model_copy(update={"figures": four.figures[:2]})

    deck = rendered(draft(block(four), block(two)))

    for slide, value in ((deck.slides[1], "14.2 crore"), (deck.slides[2], "64%")):
        [shape] = [
            untyped(s) for s in slide.shapes if s.has_text_frame and untyped(s).text == value
        ]
        size = shape.text_frame.paragraphs[0].runs[0].font.size
        # A bold figure's characters are under 0.6 em wide on average.
        assert len(value) * size.pt * 0.6 <= shape.width.pt - 14.4  # less the frame's insets
    assert [run.font.size.pt for run in runs(deck.slides[2]) if run.text == "8.1%"] == [54]


def test_a_figure_only_in_the_speaker_notes_is_noted_there_not_on_the_slide() -> None:
    table = Slide(
        layout=SlideLayout.TABLE,
        title="Pricing",
        rows=(("Plan", "Price"), ("Enterprise", "₹1,450")),
        notes="About ₹73.08 lakh a year before the discount.",
    )

    deck = rendered(draft(block(table, unsupported=("₹73.08 lakh",))))

    slide = deck.slides[1]
    assert not any(UNSUPPORTED_NOTE in text for text in texts(slide))
    assert slide.notes_slide.notes_text_frame is not None
    assert f"{UNSUPPORTED_NOTE}₹73.08 lakh" in slide.notes_slide.notes_text_frame.text


def test_a_chart_is_powerpoints_own_with_the_values_given() -> None:
    chart = Slide(
        layout=SlideLayout.CHART,
        title="Price per Plan",
        rows=(("Plan", "Price (₹ lakh)"), ("Starter", "10"), ("Enterprise", "40")),
        chart=ChartKind.COLUMN,
    )

    deck = rendered(draft(block(chart)))

    plot = chart_plot(deck.slides[1])
    assert list(plot.categories) == ["Starter", "Enterprise"]
    assert list(plot.series[0].values) == [10.0, 40.0]
    assert plot.series[0]._element.find(".//" + qn("c:formatCode")).text == "#,##0"


def test_a_bar_chart_lists_its_categories_top_down_in_order() -> None:
    chart = Slide(
        layout=SlideLayout.CHART,
        title="Seats per Region",
        rows=(("Region", "Seats"), ("North", "10"), ("South", "20")),
        chart=ChartKind.BAR,
    )

    deck = rendered(draft(block(chart)))

    plot = chart_plot(deck.slides[1])
    # A bar chart plots its first category at the foot: the last given reads first.
    assert list(plot.categories) == ["South", "North"]


def test_a_slide_the_sources_dont_cover_says_so() -> None:
    uncovered = Slide(layout=SlideLayout.BULLETS, title="Pricing Model", covered=False)

    deck = rendered(draft(block(uncovered)))

    assert NOT_COVERED in texts(deck.slides[1])


def test_the_notes_carry_what_to_say_and_the_sources() -> None:
    deck = rendered(draft(block(bullets(2))))

    notes = deck.slides[1].notes_slide.notes_text_frame
    assert notes is not None
    assert notes.text == "Say why.\n\nSources: pricing.pdf, page 3; the call's Transcript."


def test_the_deck_closes_with_its_sources_and_the_ai_note() -> None:
    deck = rendered(draft(block(bullets(2))))

    last = texts(deck.slides[len(deck.slides) - 1])
    assert "Sources" in last
    assert "pricing.pdf, page 3" in "\n".join(last)
    assert AI_NOTE in last


def test_every_slide_fades_in_and_carries_its_number() -> None:
    deck = rendered(draft(block(bullets(2)), block(bullets(8))))

    for number, slide in enumerate(deck.slides, start=1):
        assert untyped(slide.element).find(qn("p:transition")) is not None
        if number > 1:
            assert str(number) in texts(slide)


# Themes (ADR 0022)


def themed(deck: Draft, template: DeckTemplate, *ticked: Source) -> PresentationFile:
    return Presentation(BytesIO(to_pptx(artifact(*ticked), deck, "Acme weekly", template)))


def section(title: str = "Where Acme Is Today") -> Slide:
    return Slide(layout=SlideLayout.SECTION, title=title, lead="Six weeks to onboard")


def test_a_deck_is_drawn_in_its_presets_colours_and_fonts() -> None:
    deck = themed(draft(block(bullets(2))), preset_template("dracula"))
    colours = palette_of(open_template(preset_template("dracula").content))

    cover = untyped(deck.slides[0]).background.fill.fore_color.rgb
    headline = next(run for run in runs(deck.slides[1]) if run.text == "Why Telematics")
    point = next(run for run in runs(deck.slides[1]) if run.text == "Point 0")
    assert cover == colours.cover
    assert (headline.font.name, point.font.name) == ("+mj-lt", "+mn-lt")
    assert headline.font.color.rgb == colours.ink


def test_type_is_set_smaller_in_a_wider_font() -> None:
    calibri = themed(draft(block(bullets(2))), preset_template("boardroom"))
    gothic = themed(draft(block(bullets(2))), preset_template("mocha"))  # Century Gothic

    def size(deck: PresentationFile) -> float:
        return next(r for r in runs(deck.slides[1]) if r.text == "Point 0").font.size.pt

    assert size(gothic) < size(calibri)


def test_a_dark_themes_tables_have_no_white_grid() -> None:
    rows = (("Plan", "Price"), ("Growth", "₹1,150"))
    deck = themed(
        draft(block(Slide(layout=SlideLayout.TABLE, title="Pricing", rows=rows))),
        preset_template("mocha"),
    )

    [table] = [shape for shape in deck.slides[1].shapes if untyped(shape).has_table]
    style = untyped(table).table._tbl.tblPr.find(qn("a:tableStyleId"))
    assert style.text == "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # No Style, No Grid


def test_an_uploaded_themes_own_cover_and_section_layouts_are_used_and_left_tidy() -> None:
    template = DeckTemplate("Acme brand", theme_template(slides=0), own_covers=True)

    deck = themed(draft(block(section()), block(bullets(2))), template, Source.INTERNAL)

    cover, divider, content = deck.slides[0], deck.slides[1], deck.slides[2]
    assert cover.slide_layout.name == "Title Slide"
    assert untyped(cover.shapes).title.text == TITLE
    assert "Acme weekly · Prepared by CoCall for Asha · 18-Dec-2026" in texts(cover)
    assert INTERNAL_WARNING in texts(cover)
    assert divider.slide_layout.name == "Section Header"
    assert untyped(divider.shapes).title.text == "Where Acme Is Today"
    assert content.slide_layout.name == "Blank"
    # Nothing is left to say "Click to add text".
    for slide in deck.slides:
        assert all(untyped(p).text_frame.text for p in slide.placeholders)


def test_a_presets_cover_is_cocalls_own_drawn_in_its_colours() -> None:
    deck = themed(draft(block(bullets(2))), preset_template("latte"))

    assert deck.slides[0].slide_layout.name == "Blank"
    assert not list(deck.slides[0].placeholders)


def highlighted(slide: PptxSlide) -> list[str]:
    """Every highlighted run, table cells' too."""
    return [
        run.findtext(qn("a:t"))
        for run in untyped(slide).element.iter(qn("a:r"))
        if run.find(".//" + qn("a:highlight")) is not None
    ]


@pytest.mark.parametrize(
    "shown",
    [
        Slide(layout=SlideLayout.SECTION, title="The ₹45 lakh Plan", lead="Why"),
        Slide(layout=SlideLayout.SECTION, title="The Plan", lead="About ₹45 lakh"),
        Slide(layout=SlideLayout.BULLETS, title="The ₹45 lakh Plan", points=("One",)),
        Slide(layout=SlideLayout.BULLETS, title="Plan", lead="About ₹45 lakh", points=("A",)),
        Slide(layout=SlideLayout.TABLE, title="Plan", rows=(("₹45 lakh",), ("Seats",))),
    ],
)
def test_a_figure_in_a_heading_takeaway_or_header_is_highlighted_and_noted(shown: Slide) -> None:
    deck = rendered(draft(block(shown, unsupported=("₹45 lakh",))))

    assert highlighted(deck.slides[1]) == ["₹45 lakh"]
    assert f"{UNSUPPORTED_NOTE}₹45 lakh" in texts(deck.slides[1])


def test_a_figure_in_the_decks_title_is_highlighted_on_the_title_slide() -> None:
    titled = Draft("The ₹50 Lakh Deck", (), (), unsupported_in_heading=("₹50 Lakh",))

    deck = rendered(titled)

    assert highlighted(deck.slides[0]) == ["₹50 Lakh"]
    assert any(f"{UNSUPPORTED_NOTE}₹50 Lakh" in text for text in texts(deck.slides[0]))
