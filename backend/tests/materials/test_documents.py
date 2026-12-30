"""PDFs split into one document per page, refused once the split pages outgrow the limit."""

from dataclasses import replace

import pytest

from app.materials import MaterialLimits
from app.materials.documents import split_into_parts
from app.materials.errors import UnreadableMaterialError
from tests.materials.files import a_pdf

LIMITS = MaterialLimits()


async def test_a_pdf_is_one_document_per_page() -> None:
    parts = split_into_parts("deck.pdf", a_pdf("Pricing", "Support", "Terms"), LIMITS)

    assert [part.location for part in parts] == ["page 1", "page 2", "page 3"]
    assert {part.content_type for part in parts} == {"application/pdf"}


async def test_a_pdf_whose_pages_outgrow_the_unpacked_limit_is_refused() -> None:
    content = a_pdf(*(f"Page {n}" for n in range(1, 21)))
    one_page = split_into_parts("one.pdf", a_pdf("Page 1"), LIMITS)[0].content
    limits = replace(LIMITS, max_split_bytes=len(one_page) * 3)

    with pytest.raises(UnreadableMaterialError, match="too large to index once split"):
        split_into_parts("deck.pdf", content, limits)


async def test_a_csv_is_one_sheet_named_after_the_file() -> None:
    parts = split_into_parts("Q3 Pricing.CSV", "Plan,Price\nPro,₹999\n".encode(), LIMITS)

    assert [(part.location, part.content_type) for part in parts] == [
        ("sheet Q3 Pricing", "text/csv")
    ]


async def test_a_text_file_is_one_document_without_a_place() -> None:
    parts = split_into_parts("notes.md", b"# Notes\nShip by Friday.", LIMITS)

    assert [part.location for part in parts] == [""]
