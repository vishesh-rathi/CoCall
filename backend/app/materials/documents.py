"""A Material split into the documents the Knowledge Base indexes, one per page, slide or sheet,
because a managed Knowledge Base reports no location of its own (ADR 0010)."""

import csv
import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePath

import openpyxl
from openpyxl.workbook import Workbook
from pypdf import PdfWriter

from app.materials.decks import ImageRules, read_slides
from app.materials.errors import UnreadableMaterialError, damaged, nothing_readable, quoted
from app.materials.safety import MaterialLimits, decoded_text, open_pdf, too_many_pages

log = logging.getLogger(__name__)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True, slots=True)
class Part:
    location: str
    """"page 3", "slide 3", "sheet Q3", or "" for a file indexed whole."""
    content: bytes
    content_type: str


def split_into_parts(filename: str, content: bytes, limits: MaterialLimits) -> list[Part]:
    """The file's parts, after `check_upload`. Raises UnreadableMaterialError when it can't be
    split, has nothing to index, too many pages, slides or sheets, or the parts together would
    exceed the split limit (a PDF's shared images are copied into every page split from it).
    CPU-bound; uploads run it in `materials.reading`'s sandbox."""
    suffix = PurePath(filename).suffix.lower()
    try:
        parts = _parts(PurePath(filename), content, limits)
    except _TooLargeOnceSplitError:
        raise _too_large(filename) from None
    except Exception as error:
        # Parsers of untrusted files fail in countless ways; each means the file can't be read.
        log.warning("Couldn't split %r", filename, exc_info=True)
        raise damaged(filename) from error
    if not parts:
        raise nothing_readable(filename, pictures=suffix == ".pptx")
    # A slide may be several parts (its text and its pictures): count places, not parts.
    places = len({part.location for part in parts})
    if places > limits.max_pages:
        unit = {".pptx": "slides", ".xlsx": "sheets"}.get(suffix, "pages")
        raise too_many_pages(filename, places, unit, limits.max_pages)
    if sum(len(part.content) for part in parts) > limits.max_split_bytes:
        raise _too_large(filename)
    return parts


class _TooLargeOnceSplitError(Exception):
    """Raised mid-split, so a PDF whose pages each copy shared images never fills memory."""


def _too_large(filename: str) -> UnreadableMaterialError:
    return UnreadableMaterialError(
        f"{quoted(filename)} is too large to index once split into pages. Split it into "
        "smaller files and upload them separately."
    )


def _slides(content: bytes, limits: MaterialLimits) -> list[Part]:
    """Each slide's text, then each of its pictures, all at "slide N" (see `decks`)."""
    rules = ImageRules(max_images=limits.max_images, min_px=limits.min_image_px)
    parts: list[Part] = []
    for slide in read_slides(content, rules):
        location = f"slide {slide.number}"
        if slide.text:
            parts.append(Part(location, slide.text.encode(), "text/plain"))
        parts.extend(Part(location, image.content, image.content_type) for image in slide.images)
    return parts


def _parts(path: PurePath, content: bytes, limits: MaterialLimits) -> list[Part]:
    match path.suffix.lower():
        case ".pdf":
            return _pdf_pages(content, limits.max_split_bytes)
        case ".pptx":
            return _slides(content, limits)
        case ".xlsx":
            return _sheets(content)
        case ".docx":
            return [Part("", content, DOCX)]
        case ".csv":
            # A CSV is one sheet, named after the file as a spreadsheet app names it.
            return [Part(f"sheet {path.stem}", _utf8(content), "text/csv")]
        case _:
            return [Part("", _utf8(content), "text/plain")]


def text_of(content: bytes) -> str:
    """A text file's text, in whatever encoding it came."""
    text = decoded_text(content)
    if text is None:
        raise ValueError("not text")  # `check_upload` refuses these first.
    return text


def _utf8(content: bytes) -> bytes:
    """What the Knowledge Base reads text as."""
    return text_of(content).encode()


def _pdf_pages(content: bytes, max_bytes: int) -> list[Part]:
    reader = open_pdf(content)  # `check_upload` refuses one that needs a password first.
    parts: list[Part] = []
    total = 0
    for number, page in enumerate(reader.pages, start=1):
        writer = PdfWriter()
        writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        total += out.tell()
        if total > max_bytes:
            raise _TooLargeOnceSplitError
        parts.append(Part(f"page {number}", out.getvalue(), "application/pdf"))
    return parts


def open_workbook(content: bytes) -> Workbook:
    """The workbook with every sheet read to its real end: some exporters declare a size of one
    cell, which openpyxl would otherwise stop at."""
    workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    for sheet in workbook.worksheets:
        sheet.reset_dimensions()
    return workbook


def _sheets(content: bytes) -> list[Part]:
    workbook = open_workbook(content)
    try:
        # An empty sheet would be indexed for nothing.
        return [
            Part(f"sheet {sheet.title}", _as_csv(rows), "text/csv")
            for sheet in workbook.worksheets
            if (
                rows := [
                    row
                    for row in sheet.iter_rows(values_only=True)
                    if any(value is not None and str(value).strip() for value in row)
                ]
            )
        ]
    finally:
        workbook.close()


def _as_csv(rows: Iterable[Iterable[object]]) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()
