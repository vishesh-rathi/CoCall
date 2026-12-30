"""Builds the Preset Deck Themes in `app/artifacts/deck_themes/` (ADR 0022).

Each Preset is an Office template with no slides: python-pptx's own template widened to 16:9,
its colour scheme, colour map and fonts replaced by the Preset's. The palettes are copied from
their projects' published sources, listed with their licences in `deck_themes/NOTICE.md`; the
fonts are ones Office installs on Windows and macOS, so a deck looks as drawn wherever it opens.

Run from `backend/` after changing a Preset: `uv run python scripts/build_deck_themes.py`.
"""

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Inches

OUT = Path(__file__).resolve().parent.parent / "app" / "artifacts" / "deck_themes"
WIDTH = Inches(13.333)

_LIGHT_MAP = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
_DARK_MAP = {"bg1": "dk1", "tx1": "lt1", "bg2": "dk2", "tx2": "lt2"}
"""A dark Preset keeps Office's convention, dk1 dark and lt1 light, and maps its background to
the dark one, as Office's own dark themes do."""


@dataclass(frozen=True)
class Spec:
    key: str
    name: str
    dk1: str
    """Body text (the background, in a dark Preset)."""
    lt1: str
    """The background (body text, in a dark Preset)."""
    dk2: str
    """The cover's colour; in a light Preset, headings too."""
    lt2: str
    """In a dark Preset, headings and key figures."""
    accents: tuple[str, str, str, str, str, str]
    heading_font: str
    body_font: str
    dark: bool = False


SPECS = (
    Spec(
        "boardroom", "Boardroom", "1F232B", "FFFFFF", "1F3A5F", "F3F6FA",
        ("2A9D8F", "1F3A5F", "6C8EBF", "A3B8CC", "E9C46A", "E76F51"),
        "Calibri", "Calibri",
    ),
    Spec(
        # Carbon: Gray 100 text, Cool Gray 100 cover, Blue 60, Teal 50, Purple 60, Magenta 50,
        # Cyan 50, Green 60.
        "carbon", "Carbon", "161616", "FFFFFF", "121619", "F2F4F8",
        ("0F62FE", "009D9A", "8A3FFC", "EE5396", "1192E8", "198038"),
        "Arial", "Arial",
    ),
    Spec(
        # Nord: Snow Storm nord6 background, Polar Night nord0 text and nord1 cover, Frost and
        # Aurora accents.
        "nord", "Nord", "2E3440", "ECEFF4", "3B4252", "E5E9F0",
        ("5E81AC", "88C0D0", "81A1C1", "B48EAD", "A3BE8C", "D08770"),
        "Gill Sans MT", "Gill Sans MT",
    ),
    Spec(
        # Rosé Pine Dawn: base background, text, a pine cover; love, pine, gold, iris, foam, rose.
        "dawn", "Dawn", "464261", "FAF4ED", "286983", "F2E9E1",
        ("B4637A", "286983", "EA9D34", "907AA9", "56949F", "D7827E"),
        "Georgia", "Georgia",
    ),
    Spec(
        # Solarized light: base3 background, base01 text, a base02 cover; blue, cyan, magenta,
        # violet, orange, green.
        "solarized", "Solarized", "586E75", "FDF6E3", "073642", "EEE8D5",
        ("268BD2", "2AA198", "D33682", "6C71C4", "CB4B16", "859900"),
        "Rockwell", "Tw Cen MT",
    ),
    Spec(
        # Catppuccin Latte: base background, text, a mauve cover; peach, mauve, teal, blue,
        # pink, green.
        "latte", "Latte", "4C4F69", "EFF1F5", "8839EF", "E6E9EF",
        ("FE640B", "8839EF", "179299", "1E66F5", "EA76CB", "40A02B"),
        "Trebuchet MS", "Trebuchet MS",
    ),
    Spec(
        # Catppuccin Mocha: base background, text, a crust cover, lavender headings; mauve,
        # peach, teal, blue, pink, green.
        "mocha", "Mocha", "1E1E2E", "CDD6F4", "11111B", "B4BEFE",
        ("CBA6F7", "FAB387", "94E2D5", "89B4FA", "F5C2E7", "A6E3A1"),
        "Century Gothic", "Trebuchet MS",
        dark=True,
    ),
    Spec(
        # Dracula: background, foreground, a darker cover, purple headings; pink, purple, cyan,
        # green, orange, yellow.
        "dracula", "Dracula", "282A36", "F8F8F2", "21222C", "BD93F9",
        ("FF79C6", "BD93F9", "8BE9FD", "50FA7B", "FFB86C", "F1FA8C"),
        "Franklin Gothic Medium", "Franklin Gothic Book",
        dark=True,
    ),
)  # fmt: skip


def build(spec: Spec) -> bytes:
    deck = Presentation()
    widen(deck)
    master = deck.slide_master
    theme_part: Any = master.part.part_related_by(RT.THEME)
    theme = etree.fromstring(theme_part.blob)
    theme.set("name", spec.name)
    recolour(theme, spec)
    refont(theme, spec)
    theme_part._blob = etree.tostring(
        theme, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    mapping = master.element.find(qn("p:clrMap"))
    for name, value in (_DARK_MAP if spec.dark else _LIGHT_MAP).items():
        mapping.set(name, value)
    deck.core_properties.title = spec.name
    deck.core_properties.author = "CoCall"
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def widen(deck: Any) -> None:
    """python-pptx's 4:3 template at 16:9: its layouts' placeholders stretched across."""
    scale = WIDTH / deck.slide_width
    for element in (deck.slide_master.element, *(layout.element for layout in deck.slide_layouts)):
        for node in element.iter(qn("a:off"), qn("a:ext")):
            attribute = "x" if node.tag == qn("a:off") else "cx"
            node.set(attribute, str(round(int(node.get(attribute)) * scale)))
    deck.slide_width = WIDTH


def recolour(theme: Any, spec: Spec) -> None:
    scheme = theme.find(f".//{qn('a:clrScheme')}")
    scheme.set("name", spec.name)
    colours = {
        "dk1": spec.dk1,
        "lt1": spec.lt1,
        "dk2": spec.dk2,
        "lt2": spec.lt2,
        **{f"accent{n}": hex_ for n, hex_ in enumerate(spec.accents, start=1)},
        "hlink": spec.accents[0],
        "folHlink": spec.accents[3],
    }
    for name, value in colours.items():
        slot = scheme.find(qn(f"a:{name}"))
        for child in list(slot):
            slot.remove(child)
        etree.SubElement(slot, qn("a:srgbClr"), val=value)


def refont(theme: Any, spec: Spec) -> None:
    fonts = theme.find(f".//{qn('a:fontScheme')}")
    fonts.set("name", spec.name)
    for kind, typeface in (("a:majorFont", spec.heading_font), ("a:minorFont", spec.body_font)):
        fonts.find(f"{qn(kind)}/{qn('a:latin')}").set("typeface", typeface)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for spec in SPECS:
        (OUT / f"{spec.key}.pptx").write_bytes(build(spec))
        print(f"Built {spec.key}.pptx")


if __name__ == "__main__":
    main()
