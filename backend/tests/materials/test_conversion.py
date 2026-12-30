import io
import zipfile

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app.materials import MaterialLimits, UnreadableMaterialError
from app.materials.conversion import material_text, part_text
from app.materials.documents import DOCX, Part, split_into_parts
from app.materials.safety import without_controls
from tests.materials.files import a_docx, a_pdf, a_pptx, an_xlsx


def test_a_pdf_keeps_its_page_numbers() -> None:
    text = material_text("deck.pdf", a_pdf("Enterprise plan: 40 lakh", "Support: 24x7"))

    assert "[Page 1]\nEnterprise plan: 40 lakh" in text
    assert "[Page 2]\nSupport: 24x7" in text


def test_a_word_document_keeps_paragraphs_and_tables() -> None:
    content = a_docx("Renewal terms", table=[["Plan", "Price"], ["Pro", "12,000"]])

    text = material_text("terms.DOCX", content)

    assert "Renewal terms" in text
    assert "| Pro | 12,000 |" in text


def test_slides_keep_their_numbers_and_speaker_notes() -> None:
    text = material_text("pitch.pptx", a_pptx("Q3 revenue grew 18%", notes="Say it slowly"))

    assert text.startswith("[Slide 1]\nQ3 revenue grew 18%")
    assert "Notes: Say it slowly" in text


def test_a_spreadsheet_is_read_sheet_by_sheet_as_rows() -> None:
    text = material_text("prices.xlsx", an_xlsx([["Plan", "Seats"], ["Pro", 25], [None, None]]))

    assert text == "[Sheet Pricing]\n| Plan | Seats |\n| Pro | 25 |"


def test_csv_and_plain_text_are_read_as_utf8() -> None:
    assert material_text("a.csv", "Plan,Price\nPro,₹1200\n".encode()) == (
        "| Plan | Price |\n| Pro | ₹1200 |"
    )
    assert material_text("notes.txt", "﻿हमारी कीमत".encode()) == "हमारी कीमत"


@pytest.mark.parametrize(
    ("filename", "content", "reason"),
    [
        ("photo.png", b"\x89PNG", "can't read \u201cphoto.png\u201d"),
        ("broken.docx", b"not a zip", "seems to be damaged"),
        ("broken.pdf", b"%PDF-garbage", "seems to be damaged"),
        ("empty.txt", b"   ", "couldn't find any text in \u201cempty.txt\u201d"),
        ("blank.pptx", a_pptx(), "couldn't find any text or pictures"),
    ],
)
def test_a_file_that_cant_be_read_is_refused(filename: str, content: bytes, reason: str) -> None:
    with pytest.raises(UnreadableMaterialError, match=reason):
        material_text(filename, content)


def test_the_injection_screen_reads_all_a_word_document_holds() -> None:
    document = docx.Document()
    paragraph = document.add_paragraph("Body")
    document.sections[0].header.paragraphs[0].text = "Header"
    document.sections[0].footer.paragraphs[0].text = "Footer"
    document.add_table(1, 1).cell(0, 0).add_table(1, 1).cell(0, 0).text = "Nested"
    inserted = parse_xml(f"<w:ins {nsdecls('w')}><w:r><w:t>Inserted</w:t></w:r></w:ins>")
    paragraph._p.append(inserted)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
    out = io.BytesIO()
    document.save(out)

    text = part_text(Part("", out.getvalue(), DOCX))

    for words in ("Body", "Header", "Footer", "Nested", "Inserted"):
        assert words in text


def test_a_sheet_that_misstates_its_size_is_read_whole() -> None:
    """Some exporters write a dimension of A1 whatever the sheet holds."""
    rows: list[list[object]] = [["Plan", "Price"], ["Pro", 40], ["Max", 60]]
    written = an_xlsx(rows)
    misstated = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(written)) as old, zipfile.ZipFile(misstated, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b'<dimension ref="A1:B3"' in data
                data = data.replace(b'<dimension ref="A1:B3"', b'<dimension ref="A1"')
            new.writestr(name, data)

    assert "| Max | 60 |" in material_text("prices.xlsx", misstated.getvalue())
    [sheet] = split_into_parts("prices.xlsx", misstated.getvalue(), MaterialLimits())
    assert b"Max,60" in sheet.content


def test_control_characters_never_reach_the_text() -> None:
    """Postgres refuses a NUL, and XML the others, so one in a PDF's text layer failed later."""
    text = without_controls("Price\x00 40\x0b lakh\n\tnet\r\n")

    assert "\x00" not in text
    assert "\x0b" not in text
    assert "\n\tnet" in text
    assert "\x00" not in part_text(Part("", b"Price \x0040", "text/plain"))
