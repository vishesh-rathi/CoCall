"""Decks split into what the Knowledge Base indexes: each slide's text and its pictures, every
part at "slide N", with no office suite involved."""

import io
from dataclasses import replace
from typing import cast

import pptx
import pytest
from PIL import Image
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.presentation import Presentation
from pptx.shapes.graphfrm import GraphicFrame
from pptx.slide import Slide
from pptx.util import Inches

from app.materials import MaterialLimits
from app.materials.conversion import material_text
from app.materials.decks import MAX_IMAGE_BYTES
from app.materials.documents import Part, split_into_parts
from app.materials.errors import UnreadableMaterialError
from tests.materials.files import a_deck_of_pictures, picture

LIMITS = MaterialLimits()


def blank_deck() -> Presentation:
    return pptx.Presentation()


def add_slide(deck: Presentation, title: str | None = None) -> Slide:
    slide = deck.slides.add_slide(deck.slide_layouts[5 if title is not None else 6])
    if title is not None:
        assert slide.shapes.title is not None
        slide.shapes.title.text = title
    return slide


def saved(deck: Presentation) -> bytes:
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def text_of(parts: list[Part], location: str) -> str:
    [text] = [
        p.content.decode()
        for p in parts
        if p.location == location and p.content_type == "text/plain"
    ]
    return text


def images_at(parts: list[Part], location: str) -> list[Part]:
    return [p for p in parts if p.location == location and p.content_type.startswith("image/")]


def a_rich_deck() -> bytes:
    deck = blank_deck()
    add_slide(deck, "Acme Cloud for Orion Retail")

    slide = add_slide(deck, "Plans")
    rows = [["Plan", "Seats"], ["Falcon", "120"], ["Heron", "340"]]
    table = slide.shapes.add_table(3, 2, Inches(1), Inches(2), Inches(6), Inches(2)).table
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.cell(r, c).text = value

    slide = add_slide(deck, "Revenue")
    data = CategoryChartData()
    data.categories = ["Q1", "Q2", "Q3"]
    data.add_series("Revenue (crore)", (11, 17, 29.5))  # pyright: ignore[reportUnknownMemberType]
    # python-pptx's annotations are wrong here: it takes any chart data, returns the frame.
    added = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Inches(1),
        Inches(2),
        Inches(6),
        Inches(4),
        data,  # pyright: ignore[reportArgumentType]
    )
    chart = cast(GraphicFrame, added).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "Quarterly revenue"

    slide = add_slide(deck, "Terms")
    group = slide.shapes.add_group_shape()
    box = group.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
    box.text_frame.text = "Payment within 30 days"
    assert slide.notes_slide.notes_text_frame is not None
    slide.notes_slide.notes_text_frame.text = "Discount ceiling is 18 percent"

    slide = add_slide(deck)
    shot = slide.shapes.add_picture(io.BytesIO(picture(800, 400, 1)), Inches(1), Inches(1))
    shot.element.xpath("./*[1]/*[local-name()='cNvPr']")[0].set("descr", "SLA uptime table")
    return saved(deck)


async def test_each_slide_is_its_text_at_its_number() -> None:
    parts = split_into_parts("pitch.pptx", a_rich_deck(), LIMITS)

    assert text_of(parts, "slide 1") == "Acme Cloud for Orion Retail"
    assert text_of(parts, "slide 2") == "Plans\n| Plan | Seats |\n| Falcon | 120 |\n| Heron | 340 |"
    assert text_of(parts, "slide 3") == (
        "Revenue\nChart: Quarterly revenue\nRevenue (crore): Q1 11, Q2 17, Q3 29.5"
    )
    assert text_of(parts, "slide 4") == (
        "Terms\nPayment within 30 days\nNotes: Discount ceiling is 18 percent"
    )


async def test_a_picture_is_indexed_at_its_slide_with_its_alt_text() -> None:
    parts = split_into_parts("pitch.pptx", a_rich_deck(), LIMITS)

    assert text_of(parts, "slide 5") == "Image: SLA uptime table"
    [image] = images_at(parts, "slide 5")
    assert image.content_type == "image/png"
    assert Image.open(io.BytesIO(image.content)).size == (800, 400)


async def test_icons_are_skipped_and_a_picture_repeated_on_every_slide_is_indexed_once() -> None:
    deck = blank_deck()
    logo = picture(600, 300, 2)
    for n in range(1, 4):
        slide = add_slide(deck, f"Slide {n}")
        slide.shapes.add_picture(io.BytesIO(logo), Inches(8), Inches(0))
        slide.shapes.add_picture(io.BytesIO(picture(40, 40, n)), Inches(0), Inches(0))

    parts = split_into_parts("deck.pptx", saved(deck), LIMITS)

    assert [p.location for p in parts if p.content_type.startswith("image/")] == ["slide 1"]


async def test_pictures_past_the_limit_are_not_indexed() -> None:
    deck = blank_deck()
    for n in range(3):
        add_slide(deck, f"Slide {n + 1}").shapes.add_picture(
            io.BytesIO(picture(400, 400, n)), Inches(1), Inches(1)
        )
    two = replace(LIMITS, max_images=2)

    parts = split_into_parts("deck.pptx", saved(deck), two)

    assert [p.location for p in parts if p.content_type.startswith("image/")] == [
        "slide 1",
        "slide 2",
    ]


async def test_a_picture_over_awss_limit_is_shrunk_to_fit() -> None:
    deck = blank_deck()
    huge = picture(2400, 2400, noisy=True)
    assert len(huge) > MAX_IMAGE_BYTES
    add_slide(deck, "Screenshot").shapes.add_picture(io.BytesIO(huge), Inches(0), Inches(0))

    parts = split_into_parts("deck.pptx", saved(deck), LIMITS)

    [image] = images_at(parts, "slide 1")
    assert image.content_type == "image/jpeg"
    assert len(image.content) <= MAX_IMAGE_BYTES


async def test_a_slide_of_only_a_picture_keeps_its_number_and_counts_once() -> None:
    deck = blank_deck()
    add_slide(deck, "Intro")
    add_slide(deck).shapes.add_picture(io.BytesIO(picture(500, 500)), Inches(1), Inches(1))
    one_slide_each = replace(LIMITS, max_pages=2)

    parts = split_into_parts("deck.pptx", saved(deck), one_slide_each)

    assert [(p.location, p.content_type) for p in parts] == [
        ("slide 1", "text/plain"),
        ("slide 2", "image/png"),
    ]


async def test_more_slides_than_the_limit_are_refused() -> None:
    deck = blank_deck()
    for n in range(3):
        add_slide(deck, f"Slide {n + 1}")

    with pytest.raises(
        UnreadableMaterialError, match="has 3 slides; CoCall reads files of up to 2"
    ):
        split_into_parts("deck.pptx", saved(deck), replace(LIMITS, max_pages=2))


def test_the_decks_text_for_keyterms_carries_slide_numbers_charts_and_notes() -> None:
    text = material_text("pitch.pptx", a_rich_deck())

    assert "[Slide 3]\nRevenue\nChart: Quarterly revenue" in text
    assert "Notes: Discount ceiling is 18 percent" in text
    assert "[Slide 5]\nImage: SLA uptime table" in text


async def test_alt_text_that_is_only_a_file_name_is_left_out() -> None:
    deck = blank_deck()
    slide = add_slide(deck, "Team")
    shot = slide.shapes.add_picture(io.BytesIO(picture(500, 500)), Inches(1), Inches(1))
    shot.element.xpath("./*[1]/*[local-name()='cNvPr']")[0].set(
        "descr", "Screenshot 2026-11-02.PNG"
    )

    parts = split_into_parts("deck.pptx", saved(deck), LIMITS)

    assert text_of(parts, "slide 1") == "Team"


async def test_a_deck_of_only_screenshots_is_accepted_without_text() -> None:
    content = a_deck_of_pictures((800, 400), (900, 500))

    assert material_text("screenshots.pptx", content) == ""
    parts = split_into_parts("screenshots.pptx", content, LIMITS)
    assert [(p.location, p.content_type) for p in parts] == [
        ("slide 1", "image/png"),
        ("slide 2", "image/png"),
    ]


async def test_a_deck_of_only_icons_has_nothing_to_index_and_is_refused() -> None:
    with pytest.raises(UnreadableMaterialError, match="couldn't find any text or pictures"):
        split_into_parts("icons.pptx", a_deck_of_pictures((40, 40)), LIMITS)
