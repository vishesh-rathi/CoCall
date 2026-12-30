"""A PPTX deck read slide by slide, in Python: each slide's text and its pictures.

The managed Knowledge Base accepts PPTX but indexes nothing of it (a deck comes back as the
single character "a", measured in ticket 21), and reports no slide anyway. So each slide is
indexed as its own text document (title, text boxes, tables, chart data, SmartArt, alt text and
speaker notes) plus one image document per picture, which the Knowledge Base reads, text in it
included. Every document of a slide carries the location "slide N".

Pictures are taken once per deck (a logo on every slide is indexed once), only if big enough to
hold content, at most `MaterialLimits.max_images` per deck, re-encoded to fit AWS's size limit.
"""

import hashlib
import io
import logging
import re
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol, cast

import pptx
from PIL import Image
from pptx.oxml import parse_xml
from pptx.oxml.xmlchemy import BaseOxmlElement
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.slide import Slide

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 3_750_000
"""AWS's limit for a JPEG or PNG document in a Knowledge Base."""
_SHRINK = 0.75
_MAX_SHRINKS = 12
"""0.75^12 is about 3% of each side: past that the picture holds nothing worth reading."""
_JPEG_QUALITY = 85
_DIAGRAM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_FILE_NAME = re.compile(r"[^\n/\\]*\.(png|jpe?g|gif|bmp|tiff?|emf|wmf|svg|heic|webp)", re.I)
"""PowerPoint often fills alt text with the inserted file's name, which says nothing."""


class _Series(Protocol):
    """python-pptx's chart series, which it leaves untyped."""

    @property
    def name(self) -> str: ...
    @property
    def values(self) -> Iterable[float | None]: ...


class _Plot(Protocol):
    @property
    def categories(self) -> Iterable[object]: ...
    @property
    def series(self) -> Iterable[_Series]: ...


@dataclass(frozen=True, slots=True)
class SlideImage:
    content: bytes
    content_type: str


@dataclass(frozen=True, slots=True)
class SlideContent:
    number: int
    text: str
    images: list[SlideImage] = field(default_factory=list[SlideImage])


@dataclass(frozen=True, slots=True)
class ImageRules:
    """`MaterialLimits.max_images` and `min_image_px`."""

    max_images: int
    min_px: int


_NO_IMAGES = ImageRules(max_images=0, min_px=0)


def read_slides(content: bytes, rules: ImageRules = _NO_IMAGES) -> list[SlideContent]:
    """Every slide's text and the pictures `rules` allow, none by default. CPU-bound:
    run off the event loop."""
    deck = pptx.Presentation(io.BytesIO(content))
    seen: set[str] = set()
    slides: list[SlideContent] = []
    kept = 0
    for number, slide in enumerate(deck.slides, start=1):
        images: list[SlideImage] = []
        for blob in _picture_blobs(slide.shapes) if kept < rules.max_images else ():
            digest = hashlib.sha256(blob).hexdigest()
            if digest in seen or kept >= rules.max_images:
                continue
            seen.add(digest)
            if (image := _fitted(blob, rules.min_px)) is not None:
                images.append(image)
                kept += 1
        slides.append(SlideContent(number, _slide_text(slide), images))
    if rules.max_images and kept >= rules.max_images:
        log.info("A deck reached %d pictures; any more aren't indexed", rules.max_images)
    return slides


def deck_text(content: bytes) -> str:
    """The whole deck's text, each slide headed with its number."""
    return "\n\n".join(
        f"[Slide {slide.number}]\n{slide.text}" for slide in read_slides(content) if slide.text
    )


def has_pictures(content: bytes) -> bool:
    """Whether any slide holds an embedded picture (big enough or not)."""
    deck = pptx.Presentation(io.BytesIO(content))
    return any(any(True for _ in _picture_blobs(slide.shapes)) for slide in deck.slides)


def _slide_text(slide: Slide) -> str:
    parts = [text for text in _texts(slide.shapes) if text]
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    if notes is not None and notes.text.strip():
        parts.append(f"Notes: {notes.text.strip()}")
    return "\n".join(parts)


def _ungrouped(shapes: Iterable[BaseShape]) -> Iterator[BaseShape]:
    for shape in shapes:
        if isinstance(shape, GroupShape):
            yield from _ungrouped(shape.shapes)
        else:
            yield shape


def _texts(shapes: Iterable[BaseShape]) -> Iterator[str]:
    for shape in _ungrouped(shapes):
        yield _shape_text(shape)
        if alt := _alt_text(shape):
            yield f"Image: {alt}"


def _shape_text(shape: BaseShape) -> str:
    if isinstance(shape, GraphicFrame):
        if shape.has_table:
            return "\n".join(
                _row(cell.text for cell in row.cells) for row in shape.table.rows
            ).strip()
        if shape.has_chart:
            return _chart_text(shape)
        return _diagram_text(shape)
    if shape.has_text_frame:
        return shape.text_frame.text.strip()  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownVariableType]
    return ""


def _row(values: Iterable[str]) -> str:
    cells = [value.strip().replace("\n", " ") for value in values]
    return "| " + " | ".join(cells) + " |" if any(cells) else ""


def _chart_text(frame: GraphicFrame) -> str:
    """The chart's title and every series' values by category, as a chart's numbers are facts."""
    try:
        chart = frame.chart
        lines: list[str] = []
        if chart.has_title and chart.chart_title.has_text_frame:
            lines.append(f"Chart: {chart.chart_title.text_frame.text.strip()}")
        for plot in cast(Iterable[_Plot], chart.plots):
            categories = [str(c) for c in plot.categories]
            for series in plot.series:
                values = [
                    f"{c} {v:g}" if isinstance(v, float) else f"{c} {v}"
                    for c, v in zip(categories, series.values, strict=False)
                    if v is not None
                ]
                lines.append(f"{series.name}: {', '.join(values)}")
        return "\n".join(lines)
    except (KeyError, ValueError, AttributeError, TypeError):
        log.warning("Couldn't read a chart's data; indexing the slide without it", exc_info=True)
        return ""


def _diagram_text(frame: GraphicFrame) -> str:
    """SmartArt's text lives in a part of its own, which python-pptx doesn't read."""
    element = frame.element
    if element.xpath("string(.//*[local-name()='graphicData']/@uri)") != _DIAGRAM:
        return ""
    data_ids: list[str] = element.xpath(".//*[local-name()='relIds']/@*[local-name()='dm']")
    if not data_ids:
        return ""
    try:
        # python-pptx's parser: entities are never resolved, so no XML entity attacks.
        data = cast(BaseOxmlElement, parse_xml(frame.part.related_part(data_ids[0]).blob))
    except (KeyError, ValueError, SyntaxError):
        return ""
    texts: list[str] = data.xpath(".//*[local-name()='t']/text()")
    return "\n".join(t.strip() for t in texts if t.strip())


def _alt_text(shape: BaseShape) -> str:
    if not isinstance(shape, Picture):
        return ""
    described = str(shape.element.xpath("string(./*[1]/*[local-name()='cNvPr']/@descr)")).strip()
    return "" if _FILE_NAME.fullmatch(described) else described


def _picture_blobs(shapes: Iterable[BaseShape]) -> Iterator[bytes]:
    for shape in _ungrouped(shapes):
        if isinstance(shape, Picture):
            try:
                yield shape.image.blob
            except (KeyError, ValueError, AttributeError):
                continue  # A linked (not embedded) picture has no bytes in the deck.


def _fitted(blob: bytes, min_px: int) -> SlideImage | None:
    """The picture as a PNG or JPEG under AWS's limit; None if it's too small to hold content
    (icons, bullets) or isn't a raster image Pillow can read safely (EMF, WMF, SVG, bombs)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(blob)) as image:
                if min(image.size) < min_px:
                    return None
                if image.format in {"PNG", "JPEG"} and len(blob) <= MAX_IMAGE_BYTES:
                    return SlideImage(blob, f"image/{image.format.lower()}")
                image.load()
                return _encoded(image)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Warning):
        return None


def _encoded(image: Image.Image) -> SlideImage | None:
    """Transparent pictures stay PNG, the rest become JPEG; shrunk until under the limit."""
    transparent = image.mode in {"RGBA", "LA"} or "transparency" in image.info
    image = image.convert("RGBA" if transparent else "RGB")
    for _ in range(_MAX_SHRINKS):
        out = io.BytesIO()
        if transparent:
            image.save(out, "PNG", optimize=True)
        else:
            image.save(out, "JPEG", quality=_JPEG_QUALITY, optimize=True)
        if out.tell() <= MAX_IMAGE_BYTES:
            return SlideImage(out.getvalue(), "image/png" if transparent else "image/jpeg")
        width, height = image.size
        image.thumbnail((max(width * _SHRINK, 1), max(height * _SHRINK, 1)))
    return None
