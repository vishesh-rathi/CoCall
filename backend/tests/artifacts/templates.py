"""Office templates built for tests, as someone might upload them as a Deck Theme."""

import importlib
import io
import zipfile
from typing import Any

from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Emu, Inches

_ETREE: Any = importlib.import_module("lxml.etree")  # lxml ships no type stubs

TEMPLATE_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
DECK_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"


def template(
    *,
    width: int = Inches(13.333),
    height: int = Inches(7.5),
    colours: dict[str, str] | None = None,
    fonts: tuple[str, str] = ("Georgia", "Verdana"),
    background: str | None = None,
    slides: int = 1,
) -> bytes:
    """python-pptx's own template at `width` by `height`, its scheme's `colours` replaced (dk1,
    lt1, accent1…), its `fonts` (heading, body), `background` markup for its master's `p:bg`,
    with `slides` Title slides in it, saved with its thumbnail."""
    deck: Any = Presentation()
    deck.slide_width, deck.slide_height = Emu(width), Emu(height)
    master = deck.slide_master
    theme_part = master.part.part_related_by(RT.THEME)
    theme: Any = _ETREE.fromstring(theme_part.blob)
    scheme = theme.find(f".//{qn('a:clrScheme')}")
    for name, value in (colours or {}).items():
        slot = scheme.find(qn(f"a:{name}"))
        for child in list(slot):
            slot.remove(child)
        slot.append(parse_xml(f'<a:srgbClr {nsdecls("a")} val="{value}"/>'))
    font_scheme = theme.find(f".//{qn('a:fontScheme')}")
    for kind, typeface in zip(("a:majorFont", "a:minorFont"), fonts, strict=True):
        font_scheme.find(f"{qn(kind)}/{qn('a:latin')}").set("typeface", typeface)
    theme_part._blob = _ETREE.tostring(theme)
    if background is not None:
        bg = master.element.find(f"{qn('p:cSld')}/{qn('p:bg')}")
        bg.getparent().replace(bg, parse_xml(background))
    for at in range(slides):
        slide = deck.slides.add_slide(deck.slide_layouts[0])
        slide.shapes.title.text = f"Their slide {at + 1}"
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def as_potx(content: bytes) -> bytes:
    """The same package saved as a template: only its main part's content type differs."""
    source = zipfile.ZipFile(io.BytesIO(content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as copy:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "[Content_Types].xml":
                data = data.replace(DECK_TYPE.encode(), TEMPLATE_TYPE.encode())
            copy.writestr(item, data)
    return out.getvalue()


def gradient(*stops: str) -> str:
    listed = "".join(
        f'<a:gs pos="{round(at * 100_000 / max(len(stops) - 1, 1))}">'
        f'<a:srgbClr val="{stop}"/></a:gs>'
        for at, stop in enumerate(stops)
    )
    return (
        f"<p:bg {nsdecls('p', 'a')}><p:bgPr><a:gradFill><a:gsLst>{listed}</a:gsLst>"
        '<a:lin ang="5400000"/></a:gradFill><a:effectLst/></p:bgPr></p:bg>'
    )


def solid(colour: str) -> str:
    return (
        f'<p:bg {nsdecls("p", "a")}><p:bgPr><a:solidFill><a:srgbClr val="{colour}"/>'
        "</a:solidFill><a:effectLst/></p:bgPr></p:bg>"
    )
