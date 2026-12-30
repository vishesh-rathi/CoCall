"""Small Meeting Materials in every accepted format, built in memory."""

import io

import docx
import openpyxl
import pptx
from fpdf import FPDF
from PIL import Image
from pptx.util import Inches


def a_pdf(*pages: str) -> bytes:
    pdf = FPDF()
    pdf.set_font("helvetica", size=12)
    for text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 10, text)
    return bytes(pdf.output())


def a_docx(*paragraphs: str, table: list[list[str]] | None = None) -> bytes:
    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        cells = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                cells.cell(r, c).text = value
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def a_pptx(*slides: str, notes: str | None = None) -> bytes:
    deck = pptx.Presentation()
    for text in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        title = slide.shapes.title
        assert title is not None
        title.text = text
        if notes:
            slide.notes_slide.notes_text_frame.text = notes  # pyright: ignore[reportOptionalMemberAccess]
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def an_xlsx(rows: list[list[object]], sheet: str = "Pricing", *more_sheets: str) -> bytes:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.title = sheet
    for row in rows:
        worksheet.append(row)
    for title in more_sheets:
        workbook.create_sheet(title).append([title])
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def picture(width: int, height: int, seed: int = 0, *, noisy: bool = False) -> bytes:
    if noisy:
        image = Image.effect_noise((width, height), 90).convert("RGB")
    else:
        image = Image.new("RGB", (width, height), (seed * 40 % 256, 120, 200))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def a_deck_of_pictures(*sizes: tuple[int, int]) -> bytes:
    """One picture per slide, no text."""
    deck = pptx.Presentation()
    for seed, (width, height) in enumerate(sizes, start=1):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_picture(io.BytesIO(picture(width, height, seed)), Inches(1), Inches(1))
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()
