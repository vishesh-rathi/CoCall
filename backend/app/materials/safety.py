"""Checks on an uploaded file before anything parses it or any cloud service sees it.

- The name is cleaned of paths, control and direction-override characters.
- The bytes must be what the name says: a file's own signature decides its type, so a renamed
  image, program, older Office file or a deck called `.docx` is refused, saying what it really is.
- Nothing hostile can exhaust the server: an archive that unpacks too large (zip bomb), or too
  many pages, slides or sheets to split and index. DOCX, PPTX and XLSX are ZIP archives whose
  parsers inflate parts fully in memory, so the sizes the archive declares are checked first.
- Password-protected files and Office files with macros are refused up front.

Every refusal is an UnreadableMaterialError worded for the uploader (see `errors`).
"""

import codecs
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import PurePath

from pypdf import PdfReader

from app.materials.errors import (
    ACCEPTED_KINDS,
    UnreadableMaterialError,
    damaged,
    password_protected,
    quoted,
)
from app.materials.sandbox import SandboxLimits

MB = 1024 * 1024
_MAX_RATIO = 200
"""Compression ratio past which one part is taken for a zip bomb; real documents stay far below."""
_MAX_FILENAME = 255
_PDF_HEADER_WITHIN = 1024
"""A PDF may carry bytes before its `%PDF-` header, up to 1024 of them in practice; then its
`%%EOF` end marker is needed too, so a text file merely mentioning `%PDF-` isn't taken for one."""
_TEXT_SAMPLE = MB
_MAX_CONTROL_SHARE = 0.01
"""Text with more stray control characters than this is binary data with a text name."""
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")


def without_controls(text: str) -> str:
    """Extracted text without stray control characters, such as the NUL a PDF's text layer may
    hold, which Postgres refuses."""
    return _CONTROL.sub("", text)


class Kind(Enum):
    """What a file's bytes really are, whatever its name says."""

    PDF = "a PDF"
    DOCX = "a Word document"
    PPTX = "a PowerPoint deck"
    XLSX = "an Excel workbook"
    TEXT = "a text file"
    OLD_OFFICE = "an older Word, PowerPoint or Excel file"
    PROTECTED_OFFICE = "a password-protected Office file"
    OPEN_DOCUMENT = "an OpenDocument file"
    ZIP = "a ZIP archive"
    IMAGE = "an image"
    PROGRAM = "a program"
    RTF = "a Rich Text (RTF) document"
    BINARY = "not a text file"


_EXPECTED = {
    ".pdf": Kind.PDF,
    ".docx": Kind.DOCX,
    ".pptx": Kind.PPTX,
    ".xlsx": Kind.XLSX,
    ".csv": Kind.TEXT,
    ".txt": Kind.TEXT,
    ".md": Kind.TEXT,
}
_SUFFIX_OF = {Kind.PDF: ".pdf", Kind.DOCX: ".docx", Kind.PPTX: ".pptx", Kind.XLSX: ".xlsx"}
_PAGES = {
    Kind.PPTX: (re.compile(r"^ppt/slides/slide\d+\.xml$"), "slides"),
    Kind.XLSX: (re.compile(r"^xl/worksheets/sheet\d+\.xml$"), "sheets"),
}
"""The archive's member for each page, and what the format calls one."""
_RESAVE_AS = {
    ".doc": ".docx",
    ".ppt": ".pptx",
    ".pps": ".pptx",
    ".xls": ".xlsx",
    ".docm": ".docx",
    ".pptm": ".pptx",
    ".ppsx": ".pptx",
    ".xlsm": ".xlsx",
    ".odt": ".docx",
    ".odp": ".pptx",
    ".ods": ".xlsx",
    ".rtf": ".docx",
    ".key": ".pptx",
    ".pages": ".docx",
    ".numbers": ".xlsx",
}
"""Formats people often have, and the accepted one to save them as."""
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
_IMAGES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*")
_PROGRAMS = (b"MZ", b"\x7fELF", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe")


@dataclass(frozen=True, slots=True)
class MaterialLimits:
    max_upload_bytes: int = 50 * MB
    max_unpacked_bytes: int = 100 * MB
    """DOCX, PPTX and XLSX are ZIP files: one that unpacks past this is refused (zip bombs). A
    parser builds a tree several times the XML's size, so this bounds its memory too."""
    max_split_bytes: int = 250 * MB
    """The parts of one Material together, once split (a PDF's pages each copy the fonts and
    images they share)."""
    max_pages: int = 1_000
    """Pages, slides or sheets per Material."""
    max_images: int = 300
    """Pictures indexed per deck (each distinct one once); 0 indexes only the slides' text."""
    min_image_px: int = 150
    """Pictures narrower or shorter than this are icons or bullets, not content, and are skipped."""
    sandbox: SandboxLimits = field(default_factory=SandboxLimits)
    """Time and memory reading one upload may take (`materials.sandbox`)."""
    search_limit: int = 20
    """Passages retrieved per question, after AWS's reranking."""
    uploads_per_hour: int = 30
    """Materials one person may upload an hour, across meetings: each is paid-for indexing,
    storage and a keyterm call (security review F2)."""
    indexing_deadline_s: float = 3_600.0
    """A Material the Knowledge Base hasn't finished indexing by then is reported as failed,
    rather than shown as Indexing (and polled for) forever."""


DEFAULT_MATERIAL_LIMITS = MaterialLimits()


def clean_filename(filename: str) -> str:
    """The name without any folder, control or invisible formatting characters (a right-to-left
    override can disguise `cod.exe` as `exe.doc`), at most 255 characters, extension kept."""
    name = re.split(r"[/\\]", unicodedata.normalize("NFC", filename))[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in {"Cc", "Cf", "Zl", "Zp"})
    name = " ".join(name.split()).rstrip(" .")
    if name.startswith("."):
        name = "material" + name  # ".pdf" alone would read as a name with no extension.
    path = PurePath(name or "material")
    suffix = path.suffix if len(path.suffix) <= 16 else ""
    stem = (path.stem if suffix else name).strip(" .") or "material"
    return stem[: _MAX_FILENAME - len(suffix)] + suffix


def decoded_text(content: bytes) -> str | None:
    """The bytes as text (UTF-8 or UTF-16 with a byte-order mark, UTF-8, else Windows-1252), or
    None if they aren't text."""
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if content.startswith(bom):
            try:
                return _text_or_none(content.decode(encoding))
            except UnicodeDecodeError:
                return None
    if b"\x00" in content:
        return None
    for encoding in ("utf-8", "cp1252"):
        try:
            return _text_or_none(content.decode(encoding))
        except UnicodeDecodeError:
            continue
    return None


def _text_or_none(text: str) -> str | None:
    sample = text[:_TEXT_SAMPLE]
    if "\x00" in sample:
        return None
    controls = len(_CONTROL.findall(sample))
    return None if controls > _MAX_CONTROL_SHARE * max(len(sample), 1) else text


def kind_of(content: bytes) -> Kind:
    """What the bytes really are, by their signature and structure."""
    if content.lstrip().startswith(b"%PDF-") or (
        b"%PDF-" in content[:_PDF_HEADER_WITHIN] and b"%%EOF" in content[-_PDF_HEADER_WITHIN:]
    ):
        return Kind.PDF
    if content.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _archive_kind(content)
    if content.startswith(_OLE):
        return Kind.PROTECTED_OFFICE if _ENCRYPTED_PACKAGE in content else Kind.OLD_OFFICE
    if content.startswith(_IMAGES) or (content[:4] == b"RIFF" and content[8:12] == b"WEBP"):
        return Kind.IMAGE
    if content[4:12] in {b"ftypheic", b"ftypheix", b"ftypmif1"}:
        return Kind.IMAGE
    if content.startswith(_PROGRAMS):
        return Kind.PROGRAM
    if content.startswith(b"{\\rtf"):
        return Kind.RTF
    return Kind.TEXT if decoded_text(content) is not None else Kind.BINARY


def _archive_kind(content: bytes) -> Kind:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        return Kind.ZIP
    if "[Content_Types].xml" in names:
        for prefix, kind in (("word/", Kind.DOCX), ("ppt/", Kind.PPTX), ("xl/", Kind.XLSX)):
            if any(name.startswith(prefix) for name in names):
                return kind
    if "mimetype" in names:
        return Kind.OPEN_DOCUMENT
    return Kind.ZIP


def check_upload(filename: str, content: bytes, limits: MaterialLimits) -> None:
    """Raises UnreadableMaterialError if the file isn't one CoCall reads, isn't what its name
    says, is empty, too large, protected, carries macros, unpacks too large or has too many
    pages, slides or sheets. CPU-bound: callers run it off the event loop."""
    suffix = PurePath(filename).suffix.lower()
    expected = _EXPECTED.get(suffix)
    if expected is None:
        raise _not_accepted(filename, suffix)
    if not content.strip():
        raise UnreadableMaterialError(
            f"{quoted(filename)} is empty. Check it's the file you meant to upload."
        )
    if len(content) > limits.max_upload_bytes:
        raise UnreadableMaterialError(
            f"{quoted(filename)} is too large. Files up to "
            f"{limits.max_upload_bytes // MB} MB can be uploaded."
        )
    actual = kind_of(content)
    if actual is not expected:
        raise _mismatch(filename, suffix, expected, actual)
    if expected is Kind.PDF:
        _check_pdf(filename, content, limits)
    elif expected is not Kind.TEXT:
        _check_archive(filename, content, expected, limits)


def _not_accepted(filename: str, suffix: str) -> UnreadableMaterialError:
    if resave := _RESAVE_AS.get(suffix):
        return UnreadableMaterialError(
            f"CoCall can't read {suffix} files like {quoted(filename)}. Open it, save it as "
            f"{resave} and upload that."
        )
    return UnreadableMaterialError(
        f"CoCall can't read {quoted(filename)}. Upload {ACCEPTED_KINDS}."
    )


def _mismatch(filename: str, suffix: str, expected: Kind, actual: Kind) -> UnreadableMaterialError:
    if actual is Kind.PROTECTED_OFFICE:
        return password_protected(filename)
    if actual in {Kind.OLD_OFFICE, Kind.OPEN_DOCUMENT, Kind.RTF} and expected in _SUFFIX_OF:
        return UnreadableMaterialError(
            f"{quoted(filename)} is really {actual.value}, though its name ends in {suffix}. "
            f"Open it, save it as {suffix} and upload that."
        )
    if correct := _SUFFIX_OF.get(actual):
        return UnreadableMaterialError(
            f"{quoted(filename)} is really {actual.value}, though its name ends in {suffix}. "
            f"Rename it to end in {correct} and upload it again."
        )
    if actual is Kind.TEXT and expected is not Kind.TEXT:
        return UnreadableMaterialError(
            f"{quoted(filename)} isn't really {expected.value}: it holds plain text. Upload the "
            "original file, or rename it to end in .txt."
        )
    if expected is Kind.TEXT:
        return UnreadableMaterialError(
            f"{quoted(filename)} isn't a plain-text file"
            + ("" if actual is Kind.BINARY else f": it's {actual.value}")
            + f", so CoCall can't read it. Upload {ACCEPTED_KINDS}."
        )
    if actual is Kind.ZIP or actual is Kind.BINARY:
        return damaged(filename)
    return UnreadableMaterialError(
        f"{quoted(filename)} isn't really {expected.value}: it's {actual.value}. Upload "
        f"{ACCEPTED_KINDS}."
    )


def _check_archive(filename: str, content: bytes, kind: Kind, limits: MaterialLimits) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError) as error:
        raise damaged(filename) from error
    unpacked = sum(m.file_size for m in members)
    if unpacked > limits.max_unpacked_bytes:
        raise UnreadableMaterialError(
            f"{quoted(filename)} holds too much to read (over "
            f"{limits.max_unpacked_bytes // MB} MB once opened). Split it into smaller files "
            "and upload them separately."
        )
    for member in members:
        if member.file_size > MB and member.file_size > _MAX_RATIO * max(member.compress_size, 1):
            # A zip bomb, or something built to look like one: refused either way.
            raise UnreadableMaterialError(
                f"{quoted(filename)} is put together in an unusual way that CoCall refuses for "
                "safety. Open it, save a fresh copy and upload that."
            )
        if PurePath(member.filename).name.lower() == "vbaproject.bin":
            raise UnreadableMaterialError(
                f"{quoted(filename)} contains macros, which CoCall doesn't accept. Save a copy "
                f"without macros (as {_SUFFIX_OF[kind]}) and upload that."
            )
    if kind in _PAGES:
        page, unit = _PAGES[kind]
        _check_pages(filename, sum(bool(page.match(m.filename)) for m in members), unit, limits)


class PasswordNeededError(Exception):
    """The PDF opens only with a password."""


def open_pdf(content: bytes) -> PdfReader:
    """Raises PasswordNeededError. A PDF that only restricts printing or copying opens for
    anyone, with an empty password, as every PDF viewer opens it."""
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted and not reader.decrypt(""):
        raise PasswordNeededError
    return reader


def _check_pdf(filename: str, content: bytes, limits: MaterialLimits) -> None:
    try:
        pages = len(open_pdf(content).pages)
    except PasswordNeededError:
        raise password_protected(filename) from None
    except Exception as error:
        # pypdf fails in many ways on a broken file; all of them mean it can't be read.
        raise damaged(filename) from error
    if pages == 0:
        raise UnreadableMaterialError(f"{quoted(filename)} has no pages.")
    _check_pages(filename, pages, "pages", limits)


def _check_pages(filename: str, count: int, unit: str, limits: MaterialLimits) -> None:
    if count > limits.max_pages:
        raise too_many_pages(filename, count, unit, limits.max_pages)


def too_many_pages(filename: str, count: int, unit: str, most: int) -> UnreadableMaterialError:
    return UnreadableMaterialError(
        f"{quoted(filename)} has {count:,} {unit}; CoCall reads files of up to {most:,}. Split "
        "it into smaller files and upload them separately."
    )
