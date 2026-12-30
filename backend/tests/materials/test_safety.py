"""Uploads are checked before any parser or cloud service sees them: the bytes must be what the
name says, nothing hostile gets through, and every refusal says in plain words what to do."""

import io
import zipfile
from dataclasses import replace

import pytest
from fpdf import FPDF
from pypdf import PdfReader, PdfWriter

from app.materials import MaterialLimits
from app.materials.conversion import material_text, part_text
from app.materials.documents import split_into_parts
from app.materials.errors import UnreadableMaterialError
from app.materials.safety import Kind, check_upload, clean_filename, decoded_text, kind_of
from tests.materials.files import a_docx, a_pdf, a_pptx, an_xlsx

LIMITS = MaterialLimits()
MB = 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 512
PROTECTED_OFFICE = OLD_OFFICE + "EncryptedPackage".encode("utf-16-le")


def a_zip(**members: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name.replace("__", "/"), data)
    return out.getvalue()


def a_zip_bomb(unpacked_mb: int) -> bytes:
    return a_zip(
        **{"[Content_Types].xml": b"<Types/>", "word__document.xml": b"\0" * (unpacked_mb * MB)}
    )


def refusal(filename: str, content: bytes, limits: MaterialLimits = LIMITS) -> str:
    with pytest.raises(UnreadableMaterialError) as refused:
        check_upload(filename, content, limits)
    return str(refused.value)


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("notes.docx", a_docx("Enterprise is 40 lakh.")),
        ("deck.pptx", a_pptx("Pricing", "Roadmap")),
        ("prices.xlsx", an_xlsx([["Plan", "Seats"], ["Pro", 25]])),
        ("terms.pdf", a_pdf("Page one", "Page two")),
        ("pricing.txt", b"Enterprise: 40 lakh"),
        ("pricing.md", "# कीमत\n40 लाख".encode()),
        ("pricing.csv", b"Plan,Price\nPro,1200\n"),
        ("legacy.txt", "Caf\u00e9 \u2013 40 lakh".encode("cp1252")),
        ("excel-unicode.txt", "Plan\tPrice\n".encode("utf-16")),
    ],
)
def test_ordinary_files_pass(filename: str, content: bytes) -> None:
    check_upload(filename, content, LIMITS)


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (a_pdf("x"), Kind.PDF),
        (a_docx("x"), Kind.DOCX),
        (a_pptx("x"), Kind.PPTX),
        (an_xlsx([["x"]]), Kind.XLSX),
        (PNG, Kind.IMAGE),
        (b"\xff\xd8\xff\xe0" + b"\0" * 32, Kind.IMAGE),
        (b"MZ\x90\x00" + b"\0" * 32, Kind.PROGRAM),
        (OLD_OFFICE, Kind.OLD_OFFICE),
        (PROTECTED_OFFICE, Kind.PROTECTED_OFFICE),
        (a_zip(mimetype=b"application/vnd.oasis.opendocument.text"), Kind.OPEN_DOCUMENT),
        (a_zip(**{"notes.txt": b"x"}), Kind.ZIP),
        (b"{\\rtf1\\ansi hello}", Kind.RTF),
        (b"Notes that mention %PDF-1.7 near the start", Kind.TEXT),
        (bytes(range(256)) * 4, Kind.BINARY),
    ],
)
def test_a_files_kind_comes_from_its_bytes(content: bytes, kind: Kind) -> None:
    assert kind_of(content) is kind


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        (
            "deck.docx",
            a_pptx("Pricing"),
            "\u201cdeck.docx\u201d is really a PowerPoint deck, though its name ends in .docx. "
            "Rename it to end in .pptx and upload it again.",
        ),
        (
            "scan.txt",
            a_pdf("x"),
            "\u201cscan.txt\u201d is really a PDF, though its name ends in .txt. Rename it to "
            "end in .pdf and upload it again.",
        ),
        (
            "logo.pdf",
            PNG,
            "\u201clogo.pdf\u201d isn't really a PDF: it's an image. Upload a PDF, Word, "
            "PowerPoint, Excel, CSV, text or Markdown file.",
        ),
        (
            "setup.pptx",
            b"MZ\x90\x00" + b"\0" * 32,
            "\u201csetup.pptx\u201d isn't really a PowerPoint deck: it's a program.",
        ),
        (
            "old.pptx",
            OLD_OFFICE,
            "\u201cold.pptx\u201d is really an older Word, PowerPoint or Excel file, though its "
            "name ends in .pptx. Open it, save it as .pptx and upload that.",
        ),
        ("secret.xlsx", PROTECTED_OFFICE, "\u201csecret.xlsx\u201d is password-protected"),
        ("notes.docx", b"just some text", "isn't really a Word document: it holds plain text"),
        ("photo.txt", PNG, "\u201cphoto.txt\u201d isn't a plain-text file: it's an image"),
        ("data.csv", bytes(range(256)) * 4, "\u201cdata.csv\u201d isn't a plain-text file, so"),
    ],
)
def test_a_file_that_isnt_what_its_name_says_is_refused_saying_what_it_is(
    filename: str, content: bytes, message: str
) -> None:
    assert message in refusal(filename, content)


@pytest.mark.parametrize(
    ("filename", "message"),
    [
        (
            "slides.ppt",
            "CoCall can't read .ppt files like \u201cslides.ppt\u201d. Open it, save it as .pptx",
        ),
        ("macros.pptm", "save it as .pptx"),
        ("notes.odt", "save it as .docx"),
        ("photo.png", "CoCall can't read \u201cphoto.png\u201d. Upload a PDF, Word, PowerPoint"),
        ("README", "CoCall can't read \u201cREADME\u201d."),
    ],
)
def test_a_format_cocall_doesnt_read_is_refused_saying_what_to_upload(
    filename: str, message: str
) -> None:
    assert message in refusal(filename, b"anything")


def test_an_empty_file_is_refused() -> None:
    assert refusal("notes.txt", b"  \n ") == (
        "\u201cnotes.txt\u201d is empty. Check it's the file you meant to upload."
    )


def test_a_damaged_office_file_is_refused() -> None:
    truncated = a_docx("Enterprise is 40 lakh.")[:200]

    assert "seems to be damaged" in refusal("contract.docx", truncated)


def test_a_damaged_pdf_is_refused() -> None:
    assert "seems to be damaged" in refusal("terms.pdf", b"%PDF-1.7\ngarbage\n%%EOF")


def test_a_password_protected_pdf_is_refused() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(a_pdf("Secret price"))))
    writer.encrypt("hunter2")
    out = io.BytesIO()
    writer.write(out)

    assert "is password-protected" in refusal("terms.pdf", out.getvalue())


def test_a_pdf_that_opens_without_a_password_is_accepted_and_read() -> None:
    """Exported with an owner's password only, against editing: every viewer opens it."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(a_pdf("List price 40 lakh"))))
    writer.encrypt(user_password="", owner_password="hunter2")
    out = io.BytesIO()
    writer.write(out)

    check_upload("terms.pdf", out.getvalue(), LIMITS)
    [page] = split_into_parts("terms.pdf", out.getvalue(), LIMITS)
    assert "List price 40 lakh" in part_text(page)
    assert "List price 40 lakh" in material_text("terms.pdf", out.getvalue())


def with_member(content: bytes, name: str, data: bytes) -> bytes:
    out = io.BytesIO(content)
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("filename", "content", "macros"),
    [
        ("deck.pptx", a_pptx("Pricing"), "ppt/vbaProject.bin"),
        ("notes.docx", a_docx("Enterprise is 40 lakh."), "word/vbaProject.bin"),
        ("prices.xlsx", an_xlsx([["Plan", "Seats"]]), "xl/vbaProject.bin"),
    ],
)
def test_an_office_file_with_macros_is_refused(filename: str, content: bytes, macros: str) -> None:
    refused = refusal(filename, with_member(content, macros, b"\0" * 64))

    assert "contains macros" in refused
    assert f"as {filename[-5:]}" in refused


def test_a_member_that_compresses_well_but_is_small_is_accepted() -> None:
    check_upload("notes.docx", with_member(a_docx("x"), "word/padding.bin", b"\0" * MB), LIMITS)


@pytest.mark.parametrize(
    ("filename", "content"),
    [("DECK.PPTX", a_pptx("x")), ("Notes.Docx", a_docx("x")), ("TERMS.PDF", a_pdf("x"))],
)
def test_a_suffix_in_capitals_is_read_as_its_lower_case(filename: str, content: bytes) -> None:
    check_upload(filename, content, LIMITS)


@pytest.mark.parametrize("filename", ["secret.docx", "secret.pptx"])
def test_a_password_protected_office_file_named_for_any_kind_is_refused(filename: str) -> None:
    assert "is password-protected" in refusal(filename, PROTECTED_OFFICE)


def test_a_part_that_compresses_implausibly_well_is_refused_as_a_zip_bomb() -> None:
    assert "refuses for safety" in refusal("contract.docx", a_zip_bomb(20))


def test_an_archive_that_unpacks_past_the_limit_is_refused() -> None:
    small = replace(LIMITS, max_unpacked_bytes=5 * MB)

    assert "over 5 MB once opened" in refusal("contract.docx", a_zip_bomb(8), small)


def test_too_many_pages_slides_or_sheets_are_refused() -> None:
    two = replace(LIMITS, max_pages=2)

    assert "has 3 pages; CoCall reads files of up to 2" in refusal(
        "terms.pdf", a_pdf("1", "2", "3"), two
    )
    assert "has 3 slides" in refusal("deck.pptx", a_pptx("1", "2", "3"), two)
    assert "has 3 sheets" in refusal("prices.xlsx", an_xlsx([["x"]], "One", "Two", "Three"), two)


def test_exactly_as_many_pages_slides_or_sheets_as_allowed_are_accepted() -> None:
    two = replace(LIMITS, max_pages=2)

    check_upload("terms.pdf", a_pdf("1", "2"), two)
    check_upload("deck.pptx", a_pptx("1", "2"), two)
    check_upload("prices.xlsx", an_xlsx([["x"]], "One", "Two"), two)


def test_a_file_exactly_at_the_upload_limit_is_accepted() -> None:
    tiny = replace(LIMITS, max_upload_bytes=MB)

    check_upload("pricing.txt", b"x" * MB, tiny)


def test_a_file_over_the_upload_limit_is_refused() -> None:
    tiny = replace(LIMITS, max_upload_bytes=MB)

    assert refusal("pricing.txt", b"x" * (MB + 1), tiny) == (
        "\u201cpricing.txt\u201d is too large. Files up to 1 MB can be uploaded."
    )


def test_a_scanned_pdf_is_accepted_for_the_text_in_its_pictures() -> None:
    from PIL import Image

    image = io.BytesIO()
    Image.new("RGB", (400, 200), (200, 200, 200)).save(image, "PNG")
    pdf = FPDF()
    pdf.add_page()
    pdf.image(image, x=10, y=10, w=100)
    scanned = bytes(pdf.output())

    check_upload("scan.pdf", scanned, LIMITS)
    assert material_text("scan.pdf", scanned) == ""


def test_a_pdf_of_blank_pages_is_refused() -> None:
    pdf = FPDF()
    pdf.add_page()

    with pytest.raises(UnreadableMaterialError, match="couldn't find any text or pictures"):
        material_text("blank.pdf", bytes(pdf.output()))


@pytest.mark.parametrize(
    ("given", "cleaned"),
    [
        ("pricing.pdf", "pricing.pdf"),
        ("../../etc/passwd.txt", "passwd.txt"),
        ("C:\\Users\\me\\deck.pptx", "deck.pptx"),
        ("invoice\u202etxt.exe", "invoicetxt.exe"),
        ("q3\x00\nplan .docx", "q3plan.docx"),
        ("  .pdf", "material.pdf"),
        ("a" * 300 + ".pdf", "a" * 251 + ".pdf"),
    ],
)
def test_a_files_name_is_cleaned(given: str, cleaned: str) -> None:
    assert clean_filename(given) == cleaned


def test_text_is_decoded_from_the_encodings_people_save_in() -> None:
    assert decoded_text("\ufeffहमारी कीमत".encode()) == "हमारी कीमत"
    assert decoded_text("Plan\tPrice".encode("utf-16")) == "Plan\tPrice"
    assert decoded_text("Caf\u00e9 \u2013 40".encode("cp1252")) == "Caf\u00e9 \u2013 40"
    assert decoded_text(b"text\x00with a nul") is None
