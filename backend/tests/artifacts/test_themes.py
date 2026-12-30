"""Deck Themes: the Presets, the colours a deck is drawn in whatever a Theme holds, and an
uploaded template read in the sandbox, emptied and scaled (ADR 0022)."""

import io
import zipfile

import pytest
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Inches

from app.artifacts.themes import (
    DEFAULT_MARGIN,
    PRESETS,
    SLIDE_HEIGHT,
    UnreadableThemeError,
    content_margins,
    contrast,
    open_template,
    palette_of,
    preset_look,
    preset_template,
    read_theme,
    slide_size,
    type_scale,
    unique_name,
)
from tests.artifacts.templates import as_potx, gradient, solid, template


@pytest.mark.parametrize("key", [p.key for p in PRESETS])
def test_every_preset_is_an_empty_widescreen_template_whose_text_reads(key: str) -> None:
    deck = open_template(preset_template(key).content)
    colours = palette_of(deck)

    assert len(deck.slides) == 0
    assert slide_size(deck) == (Inches(13.333), SLIDE_HEIGHT)
    assert contrast(colours.ink, colours.background) >= 4.5
    assert contrast(colours.muted, colours.background) >= 4.5
    assert contrast(colours.on_cover, colours.cover) >= 4.5
    assert contrast(colours.on_strong, colours.strong) >= 4.5
    assert contrast(colours.strong, colours.background) >= 3
    assert len(colours.series) >= 2


def test_boardroom_comes_first_and_keeps_cocalls_navy_and_teal() -> None:
    look = preset_look(PRESETS[0].key)

    assert PRESETS[0].key == "boardroom"
    assert (look.cover, look.accent, look.heading_font) == ("#1F3A5F", "#2A9D8F", "Calibri")


def test_a_dark_preset_maps_its_background_to_its_dark_colour() -> None:
    mocha = preset_look("mocha")

    assert mocha.dark
    assert (mocha.background, mocha.ink) == ("#1E1E2E", "#CDD6F4")


def test_text_the_theme_colours_too_faintly_is_drawn_in_whatever_reads() -> None:
    faint = template(colours={"dk1": "EEEEEE", "lt1": "FFFFFF", "dk2": "F0F0F0"})

    colours = palette_of(open_template(faint))

    assert contrast(colours.ink, colours.background) >= 4.5
    assert contrast(colours.strong, colours.background) >= 3


def test_on_a_gradient_text_reads_against_every_stop_and_isnt_faded() -> None:
    deck = open_template(
        template(background=gradient("0B1E3F", "2F6FB5"), colours={"dk1": "FFFFFF"})
    )

    colours = palette_of(deck)

    assert colours.muted == colours.ink
    stops = [RGBColor(0x0B, 0x1E, 0x3F), RGBColor(0x2F, 0x6F, 0xB5)]
    assert min(contrast(colours.ink, stop) for stop in stops) >= 3


def test_type_is_scaled_down_for_wider_fonts() -> None:
    assert type_scale(open_template(template(fonts=("Calibri", "Calibri")))) == 1
    assert type_scale(open_template(template(fonts=("Georgia", "Verdana")))) == pytest.approx(
        1 / 1.28
    )
    assert type_scale(open_template(template(fonts=("Brand Sans", "Calibri")))) == pytest.approx(
        1 / 1.12
    )


def test_content_keeps_to_the_margins_of_the_themes_own_titles() -> None:
    deck = open_template(template(width=Inches(10)))  # python-pptx's titles: 0.5 in either side

    assert content_margins(deck) == (Inches(0.5), Inches(0.5))


def test_margins_that_cant_be_a_themes_own_are_cocalls() -> None:
    # Widened without its layouts, its titles leave 3.8 in on the right.
    deck = open_template(template(width=Inches(13.333)))

    assert content_margins(deck) == (DEFAULT_MARGIN, DEFAULT_MARGIN)


async def test_an_uploaded_template_is_emptied_of_its_slides_and_kept_with_its_picture() -> None:
    theme = await read_theme("Acme brand.pptx", template(slides=3, colours={"accent1": "E4572E"}))

    deck = Presentation(io.BytesIO(theme.content))
    assert theme.name == "Acme brand"
    assert len(deck.slides) == 0
    assert theme.look.accent == "#E4572E"
    assert theme.thumbnail is not None and theme.thumbnail.startswith(b"\xff\xd8")
    # Nor does the file keep a preview of a slide it no longer has.
    assert not any("thumbnail" in n for n in zipfile.ZipFile(io.BytesIO(theme.content)).namelist())


async def test_a_potx_template_is_read_as_a_deck() -> None:
    theme = await read_theme("brand.potx", as_potx(template(fonts=("Georgia", "Georgia"))))

    assert theme.look.heading_font == "Georgia"
    assert b"presentation.main+xml" in zipfile.ZipFile(io.BytesIO(theme.content)).read(
        "[Content_Types].xml"
    )


async def test_a_template_of_another_size_is_scaled_to_the_decks_height() -> None:
    google = template(width=Inches(10), height=Inches(5.625))

    deck = Presentation(io.BytesIO((await read_theme("slides.pptx", google)).content))

    assert slide_size(deck) == (pytest.approx(Inches(13.333), abs=Inches(0.01)), SLIDE_HEIGHT)
    title = deck.slide_layouts[0].placeholders[0]
    assert title.top is not None and title.top > Inches(1.5)  # 1.43 in in the original, by 4/3


@pytest.mark.parametrize(
    ("filename", "content", "refusal"),
    [
        ("brand.key", b"keynote", "Upload a PowerPoint deck or template"),
        ("brand.pptx", b"plain text", "brand.pptx"),
        ("portrait.pptx", template(width=Inches(7.5), height=Inches(10)), "portrait"),
    ],
)
async def test_a_file_that_cant_be_a_theme_is_refused_saying_why(
    filename: str, content: bytes, refusal: str
) -> None:
    with pytest.raises(UnreadableThemeError, match=refusal):
        await read_theme(filename, content)


async def test_a_template_that_would_fetch_something_when_opened_is_refused() -> None:
    deck = Presentation(io.BytesIO(template()))
    deck.slide_master.part.relate_to("https://tracker.example/logo.png", RT.IMAGE, is_external=True)
    out = io.BytesIO()
    deck.save(out)

    with pytest.raises(UnreadableThemeError, match="kept outside it"):
        await read_theme("brand.pptx", out.getvalue())


def test_a_second_theme_of_the_same_name_is_numbered() -> None:
    assert unique_name("Brand", []) == "Brand"
    assert unique_name("Brand", ["brand", "Brand (2)"]) == "Brand (3)"


def test_a_solid_background_is_the_background_drawn_on() -> None:
    colours = palette_of(open_template(template(background=solid("FAF4ED"))))

    assert str(colours.background) == "FAF4ED"
