"""Meeting Materials as text, read once on upload: it validates the file and feeds keyterms,
never an answer (ADR 0010).

A deck of screenshots or a scanned PDF has no text but is still a Material: the Knowledge Base
reads the text in pictures. Only a file with neither text nor pictures is refused."""

import csv
import io
import logging
from collections.abc import Callable, Iterable
from pathlib import PurePath

import docx
from defusedxml.ElementTree import fromstring
from docx.opc.package import OpcPackage
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph

from app.materials.decks import deck_text, has_pictures
from app.materials.documents import DOCX, Part, open_workbook, text_of
from app.materials.errors import (
    ACCEPTED_KINDS,
    UnreadableMaterialError,
    damaged,
    nothing_readable,
    password_protected,
    quoted,
)
from app.materials.safety import PasswordNeededError, open_pdf, without_controls

_WORD_XML = "application/vnd.openxmlformats-officedocument.wordprocessingml."

log = logging.getLogger(__name__)


def _rows(cells: Iterable[Iterable[object]]) -> list[str]:
    lines: list[str] = []
    for row in cells:
        values = ["" if value is None else str(value).strip() for value in row]
        if any(values):
            lines.append("| " + " | ".join(value.replace("\n", " ") for value in values) + " |")
    return lines


def _pdf(content: bytes) -> str:
    pages = [
        f"[Page {number}]\n{text.strip()}"
        for number, page in enumerate(open_pdf(content).pages, start=1)
        if (text := page.extract_text() or "").strip()
    ]
    return "\n\n".join(pages)


def _docx(content: bytes) -> str:
    document = docx.Document(io.BytesIO(content))
    blocks: list[str] = []
    for block in document.iter_inner_content():
        match block:
            case Paragraph() if block.text.strip():
                blocks.append(block.text.strip())
            case DocxTable():
                blocks.append(
                    "\n".join(_rows((cell.text for cell in row.cells) for row in block.rows))
                )
            case _:
                pass
    return "\n\n".join(blocks)


def _everything_in_docx(content: bytes) -> str:
    """Every paragraph in every part of a Word file: headers, footers, notes, comments, text
    boxes, tables in tables and tracked insertions too, which `_docx` leaves out and the
    Knowledge Base may index."""
    package = OpcPackage.open(io.BytesIO(content))
    parts = [
        fromstring(part.blob)
        for part in package.iter_parts()
        if part.content_type.startswith(_WORD_XML)
    ]
    paragraphs = (
        "".join(text.text or "" for text in paragraph.iter(qn("w:t"))).strip()
        for part in parts
        for paragraph in part.iter(qn("w:p"))
    )
    return "\n\n".join(filter(None, paragraphs))


def _xlsx(content: bytes) -> str:
    workbook = open_workbook(content)
    try:
        sheets = [
            f"[Sheet {sheet.title}]\n" + "\n".join(lines)
            for sheet in workbook.worksheets
            if (lines := _rows(sheet.iter_rows(values_only=True)))
        ]
    finally:
        workbook.close()
    return "\n\n".join(sheets)


def _csv(content: bytes) -> str:
    return "\n".join(_rows(csv.reader(io.StringIO(text_of(content)))))


def _plain(content: bytes) -> str:
    return text_of(content).strip()


_CONVERTERS: dict[str, Callable[[bytes], str]] = {
    ".pdf": _pdf,
    ".docx": _docx,
    ".pptx": deck_text,
    ".xlsx": _xlsx,
    ".csv": _csv,
    ".txt": _plain,
    ".md": _plain,
}


def material_text(filename: str, content: bytes) -> str:
    """The file's text, or "" for a deck or PDF of pictures only. Raises UnreadableMaterialError
    when it can't be read or holds nothing to index. CPU-bound: run it off the event loop."""
    suffix = PurePath(filename).suffix.lower()
    convert = _CONVERTERS.get(suffix)
    if convert is None:
        raise UnreadableMaterialError(
            f"CoCall can't read {quoted(filename)}. Upload {ACCEPTED_KINDS}."
        )
    try:
        text = without_controls(convert(content)).strip()
        if text:
            return text
        pictured = suffix in _PICTURED and _PICTURED[suffix](content)
    except PasswordNeededError as error:
        raise password_protected(filename) from error
    except Exception as error:
        # Parsers of untrusted files fail in countless ways; each means the file can't be read.
        log.warning("Couldn't read %r", filename, exc_info=True)
        raise damaged(filename) from error
    if not pictured:
        raise nothing_readable(filename, pictures=suffix in _PICTURED)
    return ""


def _pdf_has_pictures(content: bytes) -> bool:
    return any(len(page.images) for page in open_pdf(content).pages)


_PICTURED: dict[str, Callable[[bytes], bool]] = {".pdf": _pdf_has_pictures, ".pptx": has_pictures}
"""The formats whose pictures the Knowledge Base reads, and whether a file has any."""


def part_text(part: Part) -> str:
    """The text of one part, as the injection screen reads it; "" for a picture, whose text only
    the Knowledge Base reads. CPU-bound and fed untrusted bytes: run it in the sandbox."""
    match part.content_type:
        case "application/pdf":
            text = _pdf(part.content)
        case "text/plain" | "text/csv":
            text = part.content.decode()
        case content_type if content_type == DOCX:
            text = _everything_in_docx(part.content)
        case _:
            text = ""
    return without_controls(text)
