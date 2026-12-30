"""Deck Themes (ADR 0022): what a Deck looks like, chosen when it is requested.

A Theme is an Office template with no slides: its slide master and layouts, its colour scheme
and its pair of fonts. The renderer (`pptx`) opens it and draws each slide on it, so a deck
carries the Theme's backgrounds, master artwork, colours and fonts, and stays editable in
PowerPoint as any deck made from that template would.

- **Presets** ship with CoCall, under `deck_themes/` (see its NOTICE.md for where each palette
  comes from). They keep CoCall's own cover and section slides, drawn in the Theme's colours.
- **Uploaded Themes** are any .pptx or .potx someone uploads: read in the Materials sandbox as
  any upload is, emptied of slides, scaled to CoCall's 7.5 in slide height when they're another
  size, and kept for whoever uploaded them. Their own title and section layouts are the deck's
  cover and section slides.

From whatever a template holds, `palette_of` derives the few colours the renderer draws with,
each checked for contrast against what it sits on: a Theme is someone else's design, so its
colours are taken as a starting point, never trusted to be readable.
"""

import colorsys
import io
import logging
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from itertools import chain, count
from pathlib import PurePath
from typing import Any, cast

from PIL import Image, UnidentifiedImageError
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.presentation import Presentation as PresentationFile
from pptx.slide import SlideLayout
from pptx.util import Emu, Inches

from app.materials import (
    MB,
    MaterialLimits,
    UnreadableMaterialError,
    check_upload,
    clean_filename,
    in_sandbox,
    sandbox,
)

log = logging.getLogger(__name__)

sandbox.preload(__name__)

SLIDE_HEIGHT = Inches(7.5)
"""Every Theme's slides are this tall: the renderer lays slides out by it, and a Theme of
another size is scaled to it. Their width follows the Theme: 13.33 in at 16:9, 10 in at 4:3."""

MAX_THEME_BYTES = 20 * MB
THEME_SUFFIXES = (".pptx", ".potx")

_THUMBNAIL_PX = 480
"""An Uploaded Theme's thumbnail, at most this wide or tall: a few tens of KB as a JPEG."""
_MAX_THUMBNAIL_BYTES = 2 * MB
_LIMITS = MaterialLimits(max_upload_bytes=MAX_THEME_BYTES)

_TEMPLATE_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
_PRESENTATION_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
)

# Contrast each colour must reach against what it sits on (WCAG ratios).
_TEXT_CONTRAST = 4.5
_LARGE_CONTRAST = 3.0
"""Headings, key figures and the shapes that carry them."""
_MARK_CONTRAST = 1.8
"""Accent bars, bullets and chart series: marks, not text."""


class UnreadableThemeError(ValueError):
    """The file can't be taken as a Theme. Its message is for whoever uploaded it."""


# Colours


def _channels(colour: RGBColor) -> tuple[int, int, int]:
    rgb = cast(tuple[int, int, int], colour)
    return rgb[0], rgb[1], rgb[2]


def _luminance(colour: RGBColor) -> float:
    def linear(channel: int) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _channels(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: RGBColor, b: RGBColor) -> float:
    """The WCAG contrast ratio of two colours, from 1 to 21."""
    lighter, darker = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def blend(colour: RGBColor, into: RGBColor, share: float) -> RGBColor:
    """`colour` moved `share` of the way to `into`."""
    mixed = (
        round(c + (i - c) * share) for c, i in zip(_channels(colour), _channels(into), strict=True)
    )
    return RGBColor(*mixed)


def _worst(colour: RGBColor, grounds: Sequence[RGBColor]) -> float:
    """`colour`'s contrast where it is lowest against what it may sit on: every stop of a
    gradient background, say."""
    return min(contrast(colour, ground) for ground in grounds)


def _readable(
    colour: RGBColor, on: Sequence[RGBColor], *, at_least: float, ink: RGBColor
) -> RGBColor:
    """`colour` if it reads on all of `on`; else `colour` moved toward `ink` until it does,
    or `ink` itself."""
    for step in range(11):
        candidate = blend(colour, ink, step / 10)
        if _worst(candidate, on) >= at_least:
            return candidate
    return ink


def _clearest(on: Sequence[RGBColor], *choices: RGBColor) -> RGBColor:
    return max(choices, key=lambda choice: _worst(choice, on))


WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BLACK = RGBColor(0x11, 0x11, 0x11)


@dataclass(frozen=True, slots=True)
class Palette:
    """The colours a deck is drawn in, each readable on what it sits on."""

    background: RGBColor
    """The slides' own background, as the Theme paints it."""
    ink: RGBColor
    """Body text."""
    strong: RGBColor
    """Headings in the body, key figures, table headers and numbered discs."""
    on_strong: RGBColor
    """Text on `strong`."""
    accent: RGBColor
    """The rule under each headline, bullets, card edges, the quote mark."""
    muted: RGBColor
    """Takeaways, labels, footers."""
    soft: RGBColor
    """Rules and gridlines."""
    band: RGBColor
    """Cards and alternate table rows."""
    cover: RGBColor
    """CoCall's own cover and section slides (a Preset's)."""
    on_cover: RGBColor
    cover_accent: RGBColor
    """The rule on a cover: the accent, or `on_cover` where the accent doesn't show on it."""
    cover_soft: RGBColor
    """Subtitles and bylines on a cover."""
    warning: RGBColor
    """Unsupported Figures and the Internal warning: amber, light or dark as the slide is."""
    on_warning: RGBColor
    flag_fill: RGBColor
    """The highlight behind an Unsupported Figure."""
    series: tuple[RGBColor, ...]
    """Chart series and doughnut slices, in order."""

    @property
    def dark(self) -> bool:
        return _luminance(self.background) < 0.18


@dataclass(frozen=True, slots=True)
class Look:
    """What the Panel shows of a Theme before it is chosen: its colours as #RRGGBB, its fonts."""

    background: str
    ink: str
    strong: str
    accent: str
    cover: str
    on_cover: str
    series: tuple[str, ...]
    heading_font: str
    body_font: str
    dark: bool


@dataclass(frozen=True, slots=True)
class DeckTemplate:
    """A Theme as the renderer takes it."""

    name: str
    content: bytes
    """A .pptx with no slides."""
    own_covers: bool = False
    """Whether its own title and section layouts make the deck's cover and section slides
    (an Uploaded Theme's); else CoCall draws them in its colours (a Preset's)."""


# Reading a template


def open_template(content: bytes) -> PresentationFile:
    return Presentation(io.BytesIO(content))


def palette_of(deck: PresentationFile) -> Palette:
    """The colours to draw `deck`'s slides in, from its first master's colour scheme and
    background, each made readable where the Theme's own isn't."""
    scheme = _Scheme.of(deck)
    layout = blank_layout(deck)
    grounds = scheme.grounds(layout)
    background = blend(grounds[0], grounds[-1], 0.5)
    # Faded text only on a plain background: on a picture or gradient it may sit on the
    # lightest or darkest part, so it keeps the full strength of the Theme's own text.
    fade = 0.35 if scheme.plain(layout) else 0.0
    light, dark = scheme.named("lt1"), scheme.named("dk1")
    # The Theme's text colour stays where it reads at heading size: its designer chose it
    # for this background. Body text then takes whichever reads best.
    ink = scheme.mapped("tx1")
    if _worst(ink, grounds) < _LARGE_CONTRAST:
        ink = _clearest(grounds, light, dark, WHITE, BLACK)
    accents = [scheme.mapped(f"accent{n}") for n in range(1, 7)]
    marks = [a for a in accents if _worst(a, grounds) >= _MARK_CONTRAST] or [ink]
    strong = next(
        (c for c in (scheme.mapped("tx2"), *accents) if _worst(c, grounds) >= _LARGE_CONTRAST),
        ink,
    )
    # A cover takes the scheme's deep second colour when white or the light colour reads on
    # it, the way Office's own covers do; else the headings' colour.
    deep = scheme.named("dk2")
    cover = deep if _worst(_clearest([deep], light, WHITE), [deep]) >= _TEXT_CONTRAST else strong
    on_cover = _clearest([cover], light, WHITE, dark, BLACK)
    dark_slides = _luminance(background) < 0.18
    warning = RGBColor(0xFB, 0xBF, 0x24) if dark_slides else RGBColor(0xB4, 0x53, 0x09)
    return Palette(
        background=background,
        ink=ink,
        strong=strong,
        on_strong=_clearest([strong], background, ink, WHITE, BLACK),
        accent=marks[0],
        muted=_readable(blend(ink, background, fade), grounds, at_least=_TEXT_CONTRAST, ink=ink),
        soft=blend(ink, background, 0.75),
        band=blend(ink, background, 0.94 if dark_slides else 0.955),
        cover=cover,
        on_cover=on_cover,
        cover_accent=marks[0] if contrast(marks[0], cover) >= _MARK_CONTRAST else on_cover,
        cover_soft=_readable(
            blend(on_cover, cover, 0.25), [cover], at_least=_TEXT_CONTRAST, ink=on_cover
        ),
        warning=warning,
        on_warning=_clearest([warning], WHITE, BLACK),
        flag_fill=RGBColor(0x45, 0x34, 0x0E) if dark_slides else RGBColor(0xFD, 0xF1, 0xD8),
        series=tuple(marks[:4])
        if len(marks) >= 2
        else (marks[0], blend(marks[0], background, 0.5)),
    )


def text_on(deck: PresentationFile, layout: SlideLayout) -> RGBColor:
    """Text that reads on slides of `layout`, whatever its background: for what CoCall adds to
    an Uploaded Theme's own cover."""
    scheme = _Scheme.of(deck)
    grounds = scheme.grounds(layout)
    return _clearest(grounds, scheme.mapped("tx1"), scheme.named("lt1"), WHITE, BLACK)


def content_margins(deck: PresentationFile) -> tuple[int, int]:
    """How far from the left and right edges content keeps: where the Theme's own slide titles
    stand, so its edge artwork stays clear; 0.6 in where that can't be told."""
    width, _ = slide_size(deck)
    for kind in ("titleOnly", "obj", None):
        layout = cover_layout(deck, kind) if kind else None
        holder: Any = layout if layout is not None else deck.slide_master
        title = next(
            (p for p in holder.placeholders if p.placeholder_format.type in TITLE_TYPES), None
        )
        if title is None or title.left is None or title.width is None:
            continue
        left, right = int(title.left), int(width - title.left - title.width)
        if all(_MIN_MARGIN <= m <= _MAX_MARGIN for m in (left, right)):
            return left, right
    return DEFAULT_MARGIN, DEFAULT_MARGIN


DEFAULT_MARGIN = Inches(0.6)
"""A Preset's margins, and an Uploaded Theme's whose own can't be told."""
_MIN_MARGIN = Inches(0.3)
_MAX_MARGIN = Inches(2.5)
TITLE_TYPES = frozenset({PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE})


def fonts_of(deck: PresentationFile) -> tuple[str, str]:
    """The Theme's heading and body fonts (its major and minor Latin typefaces)."""
    fonts = _Scheme.of(deck).theme.find(f".//{qn('a:fontScheme')}")
    if fonts is None:
        return "Calibri", "Calibri"

    def typeface(kind: str) -> str:
        latin = fonts.find(f"{qn(kind)}/{qn('a:latin')}")
        return (latin.get("typeface") if latin is not None else None) or "Calibri"

    return typeface("a:majorFont"), typeface("a:minorFont")


_FONT_WIDTHS = {
    "calibri": 1.0,
    "calibri light": 1.0,
    "corbel": 1.0,
    "candara": 1.01,
    "tw cen mt": 1.03,
    "gill sans mt": 1.03,
    "gill sans": 1.03,
    "constantia": 1.04,
    "aptos": 1.05,
    "aptos display": 1.05,
    "cambria": 1.05,
    "georgia": 1.09,
    "trebuchet ms": 1.09,
    "franklin gothic book": 1.09,
    "franklin gothic medium": 1.09,
    "garamond": 0.96,
    "arial": 1.12,
    "helvetica": 1.12,
    "helvetica neue": 1.12,
    "rockwell": 1.13,
    "century gothic": 1.16,
    "verdana": 1.28,
}
"""How wide each font sets text, against Calibri, measured on a sentence of a deck's prose."""
_UNKNOWN_FONT_WIDTH = 1.12
_SMALLEST_TYPE_SCALE = 0.78


def type_scale(deck: PresentationFile) -> float:
    """What the renderer's type sizes, chosen for Calibri, are multiplied by so the Theme's
    wider fonts fit the same boxes: 1 for Calibri, about 0.86 for Century Gothic."""
    widest = max(_FONT_WIDTHS.get(font.casefold(), _UNKNOWN_FONT_WIDTH) for font in fonts_of(deck))
    return max(_SMALLEST_TYPE_SCALE, min(1.0, 1 / widest))


def look_of(deck: PresentationFile) -> Look:
    palette = palette_of(deck)
    heading, body = fonts_of(deck)
    return Look(
        background=_hex(palette.background),
        ink=_hex(palette.ink),
        strong=_hex(palette.strong),
        accent=_hex(palette.accent),
        cover=_hex(palette.cover),
        on_cover=_hex(palette.on_cover),
        series=tuple(_hex(c) for c in palette.series),
        heading_font=heading,
        body_font=body,
        dark=palette.dark,
    )


def slide_size(deck: PresentationFile) -> tuple[int, int]:
    """Width and height in EMU: python-pptx's are untyped and None when the file leaves them
    out, which PowerPoint reads as 10 by 7.5 in."""
    presentation: Any = deck
    width: int | None = presentation.slide_width
    height: int | None = presentation.slide_height
    return width or Inches(10), height or SLIDE_HEIGHT


def blank_layout(deck: PresentationFile) -> SlideLayout:
    """The layout content slides are drawn on: the Theme's Blank, else its emptiest."""
    layouts = list(deck.slide_layouts)
    marked = [layout for layout in layouts if _type_of(layout) == "blank"]
    if marked:
        return marked[0]
    return min(layouts, key=lambda layout: len(layout.placeholders))


def cover_layout(deck: PresentationFile, kind: str) -> SlideLayout | None:
    """The Theme's layout of `kind`: "title" for a cover, "secHead" for a section."""
    return next((layout for layout in deck.slide_layouts if _type_of(layout) == kind), None)


def _type_of(layout: SlideLayout) -> str | None:
    element: Any = layout.element
    return element.get("type")


def _hex(colour: RGBColor) -> str:
    return f"#{colour}"


class _Scheme:
    """A master's colour scheme, its colour map and its background."""

    def __init__(self, master: Any, theme: Any) -> None:
        self._master = master
        self.theme = theme
        scheme = theme.find(f".//{qn('a:clrScheme')}")
        self._colours: dict[str, RGBColor] = {}
        for child in scheme if scheme is not None else ():
            name = cast(str, child.tag).rsplit("}", 1)[-1]
            colour = _literal(next(iter(child), None))
            if colour is not None:
                self._colours[name] = colour
        mapping = master.find(qn("p:clrMap"))
        self._map: dict[str, str] = dict(mapping.attrib) if mapping is not None else {}

    @classmethod
    def of(cls, deck: PresentationFile) -> "_Scheme":
        master = deck.slide_masters[0]
        theme = cast(Any, parse_xml(master.part.part_related_by(RT.THEME).blob))
        return cls(master.element, theme)

    def named(self, name: str) -> RGBColor:
        """A scheme colour by its own name (dk1, lt1, dk2, lt2, accent1…)."""
        return self._colours.get(name) or _OFFICE[name]

    def mapped(self, name: str) -> RGBColor:
        """A colour as slides refer to it (bg1, tx1, bg2, tx2, accent1…), through the map."""
        aliases = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
        return self.named(self._map.get(name, aliases.get(name, name)))

    def plain(self, layout: SlideLayout) -> bool:
        """Whether slides on `layout` have a background of one colour: not a picture or a
        gradient, whose colour under any one line of text can't be told."""
        bg = next(iter(self._backgrounds(layout)), None)
        if bg is None:
            return True
        properties = bg.find(qn("p:bgPr"))
        if properties is not None:
            return properties.find(qn("a:solidFill")) is not None
        fill = self._theme_fill(bg.find(qn("p:bgRef")))
        return fill is None or cast(str, fill.tag) == qn("a:solidFill")

    def grounds(self, layout: SlideLayout) -> list[RGBColor]:
        """The colours slides on `layout` show behind text: its own background, else the
        master's; every stop of a gradient; a picture's bg1 (the colour Office lays text out
        against, as it can't be told from the picture)."""
        for bg in self._backgrounds(layout):
            if colours := self._background_colours(bg):
                return colours
        return [self.mapped("bg1")]

    def _backgrounds(self, layout: SlideLayout) -> list[Any]:
        """`layout`'s own background, then the master's, whichever there are."""
        holders: tuple[Any, ...] = (layout.element, self._master)
        found = [holder.find(f"{qn('p:cSld')}/{qn('p:bg')}") for holder in holders]
        return [bg for bg in found if bg is not None]

    def _theme_fill(self, reference: Any) -> Any:
        """The theme's background fill that `reference` names, as one past 1000 does, if any."""
        styles = self.theme.find(f".//{qn('a:bgFillStyleLst')}")
        if reference is None or styles is None:
            return None
        index = int(reference.get("idx", "0")) - 1001
        return styles[index] if 0 <= index < len(styles) else None

    def _background_colours(self, bg: Any) -> list[RGBColor]:
        properties = bg.find(qn("p:bgPr"))
        if properties is not None:
            fills = (self._fill_colours(fill, None) for fill in properties)
            return next((colours for colours in fills if colours), list[RGBColor]())
        reference = bg.find(qn("p:bgRef"))
        placeholder = self.colour(next(iter(reference), None)) if reference is not None else None
        if placeholder is None:
            return []
        fill = self._theme_fill(reference)  # Drawn in the reference's own colour.
        return (self._fill_colours(fill, placeholder) if fill is not None else []) or [placeholder]

    def _fill_colours(self, fill: Any, placeholder: RGBColor | None) -> list[RGBColor]:
        tag = cast(str, fill.tag)
        if tag == qn("a:solidFill"):
            colour = self.colour(next(iter(fill), None), placeholder)
            return [colour] if colour is not None else []
        if tag == qn("a:gradFill"):
            stops = fill.findall(f"{qn('a:gsLst')}/{qn('a:gs')}")
            found = (self.colour(next(iter(stop), None), placeholder) for stop in stops)
            return [colour for colour in found if colour is not None]
        return []

    def colour(self, element: Any, placeholder: RGBColor | None = None) -> RGBColor | None:
        """A DrawingML colour element as RGB, its luminance and shade modifiers applied;
        `placeholder` stands for phClr, a theme fill's colour as whatever refers to it."""
        if element is None:
            return None
        tag = cast(str, element.tag)
        if tag == qn("a:schemeClr"):
            name = element.get("val", "")
            base = (placeholder or self.mapped("tx1")) if name == "phClr" else self.mapped(name)
        else:
            base = _literal(element)
        return _modified(base, element) if base is not None else None


def _literal(element: Any) -> RGBColor | None:
    if element is None:
        return None
    tag = cast(str, element.tag)
    value: str | None = None
    if tag == qn("a:srgbClr"):
        value = element.get("val")
    elif tag == qn("a:sysClr"):
        value = element.get("lastClr")
    from_string = cast(Any, RGBColor).from_string
    try:
        return cast(RGBColor, from_string(value)) if value else None
    except ValueError:
        return None


def _modified(colour: RGBColor, element: Any) -> RGBColor:
    """`lumMod`, `lumOff`, `tint` and `shade`, as Office applies them."""
    r, g, b = (c / 255 for c in _channels(colour))
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    for modifier in element:
        name = cast(str, modifier.tag).rsplit("}", 1)[-1]
        share = int(modifier.get("val", "100000")) / 100_000
        if name in {"lumMod", "shade"}:
            lightness *= share
        elif name == "lumOff":
            lightness += share
        elif name == "tint":
            lightness = lightness * share + (1 - share)
    lightness = min(1.0, max(0.0, lightness))
    rgb = colorsys.hls_to_rgb(hue, lightness, saturation)
    return RGBColor(*(round(c * 255) for c in rgb))


_OFFICE = {
    "dk1": RGBColor(0x00, 0x00, 0x00),
    "lt1": RGBColor(0xFF, 0xFF, 0xFF),
    "dk2": RGBColor(0x0E, 0x28, 0x41),
    "lt2": RGBColor(0xE8, 0xE8, 0xE8),
    "accent1": RGBColor(0x15, 0x60, 0x82),
    "accent2": RGBColor(0xE9, 0x71, 0x32),
    "accent3": RGBColor(0x19, 0x6B, 0x24),
    "accent4": RGBColor(0x0F, 0x9E, 0xD5),
    "accent5": RGBColor(0xA0, 0x2B, 0x93),
    "accent6": RGBColor(0x4E, 0xA7, 0x2E),
    "hlink": RGBColor(0x46, 0x78, 0x86),
    "folHlink": RGBColor(0x96, 0x60, 0x7D),
}
"""Office's own scheme, for any colour a Theme leaves out."""


# Presets


@dataclass(frozen=True, slots=True)
class Preset:
    key: str
    name: str
    blurb: str
    """What it suits, in a few words."""
    credit: str
    """Whose palette it is."""


PRESETS: tuple[Preset, ...] = (
    Preset("boardroom", "Boardroom", "Navy and teal, crisp and calm", "CoCall"),
    Preset("carbon", "Carbon", "IBM's blues on bright white", "IBM Carbon Design System"),
    Preset("nord", "Nord", "Cool arctic greys and frost blues", "Nord by Arctic Ice Studio"),
    Preset("dawn", "Dawn", "Warm paper, rose and pine, in serif", "Rosé Pine"),
    Preset("solarized", "Solarized", "Cream and ink with precise accents", "Solarized"),
    Preset("latte", "Latte", "Soft pastels with a violet cover", "Catppuccin"),
    Preset("mocha", "Mocha", "Pastels on deep espresso, for dark rooms", "Catppuccin"),
    Preset("dracula", "Dracula", "Neon accents on midnight purple", "Dracula Theme"),
)
_PRESETS = {preset.key: preset for preset in PRESETS}


def preset(key: str) -> Preset | None:
    return _PRESETS.get(key)


@cache
def preset_template(key: str) -> DeckTemplate:
    """The Preset's template, read once. Raises KeyError for no such Preset."""
    found = _PRESETS[key]
    content = resources.files("app.artifacts").joinpath("deck_themes", f"{key}.pptx").read_bytes()
    return DeckTemplate(name=found.name, content=content)


@cache
def preset_look(key: str) -> Look:
    return look_of(open_template(preset_template(key).content))


# Uploads


@dataclass(frozen=True, slots=True)
class ReadTheme:
    """An uploaded file, read as a Theme."""

    name: str
    """Its file's name without the extension, as the Panel lists it."""
    filename: str
    content: bytes
    """The template, emptied of slides and scaled to `SLIDE_HEIGHT`."""
    look: Look
    thumbnail: bytes | None
    """The first slide's picture the file was saved with, as a JPEG at most `_THUMBNAIL_PX`
    across; None if it had none."""


async def read_theme(filename: str, content: bytes) -> ReadTheme:
    """The Theme in an uploaded file, read in the Materials sandbox. Raises
    UnreadableThemeError, worded for the uploader."""
    name = clean_filename(filename)
    if PurePath(name).suffix.lower() not in THEME_SUFFIXES:
        raise UnreadableThemeError(
            f"CoCall can't use “{name}” as a theme. Upload a PowerPoint deck or template "
            "(.pptx or .potx)."
        )
    try:
        return await in_sandbox(theme_in, name, content, _LIMITS, returns=ReadTheme)
    except UnreadableMaterialError as error:
        raise UnreadableThemeError(str(error)) from error


def theme_in(filename: str, content: bytes, limits: MaterialLimits) -> ReadTheme:
    """`read_theme`'s work, run in the sandbox: fed untrusted bytes."""
    # A template is a deck by its contents: checked as one, opened as one.
    check_upload(str(PurePath(filename).with_suffix(".pptx")), content, limits)
    try:
        deck = open_template(_as_presentation(content))
    except Exception as error:  # Any parser failure means the same to the uploader.
        log.info("Couldn't open an uploaded theme: %r", error)
        raise UnreadableMaterialError(
            f"“{filename}” seems to be damaged, so CoCall couldn't open it. Open it in "
            "PowerPoint, save a fresh copy and upload that."
        ) from None
    width, height = slide_size(deck)
    if not deck.slide_layouts or width <= 0 or height <= 0:
        raise UnreadableMaterialError(f"“{filename}” has no slide layouts to build a deck on.")
    if width < height:
        raise UnreadableMaterialError(
            f"“{filename}” has portrait slides. Decks are landscape: upload a 16:9 or 4:3 theme."
        )
    thumbnail = _thumbnail(content)
    _empty(deck)
    if _links_outside(deck):
        raise UnreadableMaterialError(
            f"“{filename}” links to a picture or file kept outside it, which every deck made with "
            "it would load. In PowerPoint, replace the linked pictures with inserted ones, then "
            "upload it again."
        )
    _scale_to_height(deck)
    out = io.BytesIO()
    deck.save(out)
    return ReadTheme(
        name=PurePath(filename).stem,
        filename=filename,
        content=out.getvalue(),
        look=look_of(deck),
        thumbnail=thumbnail,
    )


def _as_presentation(content: bytes) -> bytes:
    """A .potx's bytes as a .pptx's: the same package, its main part typed as a deck."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        types = archive.read("[Content_Types].xml")
        if _TEMPLATE_TYPE.encode() not in types:
            return content
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as copy:
            for item in archive.infolist():
                data = archive.read(item)
                if item.filename == "[Content_Types].xml":
                    data = data.replace(_TEMPLATE_TYPE.encode(), _PRESENTATION_TYPE.encode())
                copy.writestr(item, data)
    return out.getvalue()


def _empty(deck: PresentationFile) -> None:
    """Every slide gone, and what pointed at them: what's left is the template."""
    presentation: Any = deck.element
    slide_ids: Any = presentation.find(qn("p:sldIdLst"))
    if slide_ids is not None:
        for slide_id in list(slide_ids):
            deck.part.drop_rel(slide_id.get(qn("r:id")))
            slide_ids.remove(slide_id)
    stale_parts: tuple[Any, ...] = (
        presentation.find(qn("p:custShowLst")),
        presentation.find(qn("p:extLst")),
    )
    for stale in stale_parts:
        if stale is not None:
            presentation.remove(stale)  # Sections and custom shows name the slides gone.
    package: Any = deck.part.package
    # python-pptx has no API for the package's own relationships.
    for rel_id, rel in list(package._rels.items()):
        if rel.reltype == RT.THUMBNAIL:
            package.drop_rel(rel_id)  # The file's preview would show a slide that's gone.


def _links_outside(deck: PresentationFile) -> bool:
    """Whether opening it would fetch something: any link but one a person clicks."""
    return any(
        rel.is_external and rel.reltype != RT.HYPERLINK
        for part in deck.part.package.iter_parts()
        for rel in part.rels.values()
    )


def _scale_to_height(deck: PresentationFile) -> None:
    """A template of another size, its masters and layouts scaled evenly to `SLIDE_HEIGHT`:
    shapes, type and lines, so a 10 by 5.63 in Google Slides theme fills 13.33 by 7.5 in."""
    width, height = slide_size(deck)
    if height == SLIDE_HEIGHT:
        return
    scale = SLIDE_HEIGHT / height
    for master in deck.slide_masters:
        for element in (master.element, *(layout.element for layout in master.slide_layouts)):
            _scale(element, scale)
    deck.slide_width = Emu(round(width * scale))
    deck.slide_height = SLIDE_HEIGHT


_SCALED: dict[str, tuple[str, ...]] = {
    qn("a:off"): ("x", "y"),
    qn("a:ext"): ("cx", "cy"),
    qn("a:chOff"): ("x", "y"),
    qn("a:chExt"): ("cx", "cy"),
    qn("a:rPr"): ("sz",),
    qn("a:defRPr"): ("sz",),
    qn("a:endParaRPr"): ("sz",),
    qn("a:ln"): ("w",),
    qn("a:bodyPr"): ("lIns", "tIns", "rIns", "bIns"),
}


def _scale(element: Any, scale: float) -> None:
    for node in element.iter():
        for attribute in _SCALED.get(cast(str, node.tag), ()):
            value = node.get(attribute)
            if value is not None and value.lstrip("-").isdigit():
                node.set(attribute, str(round(int(value) * scale)))


def _thumbnail(content: bytes) -> bytes | None:
    """The picture of its first slide the file was saved with, redrawn as a small JPEG: what
    the file said it was is never passed on."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = [n for n in archive.namelist() if n.lower().startswith("docprops/thumbnail.")]
        if not names or archive.getinfo(names[0]).file_size > _MAX_THUMBNAIL_BYTES:
            return None
        data = archive.read(names[0])
    try:
        with Image.open(io.BytesIO(data)) as picture:
            if picture.format not in {"JPEG", "PNG"}:
                return None
            picture.thumbnail((_THUMBNAIL_PX, _THUMBNAIL_PX))
            out = io.BytesIO()
            picture.convert("RGB").save(out, "JPEG", quality=82, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
    return out.getvalue()


def unique_name(name: str, taken: Sequence[str]) -> str:
    """`name`, or "name (2)" and so on when someone already has a Theme by that name."""
    used = {t.casefold() for t in taken}
    names = chain([name], (f"{name} ({number})" for number in count(2)))
    return next(free for free in names if free.casefold() not in used)
