"""A Deck's Outline read from its file: just the text, in the sandbox, refused with a reason
when it can't be one (ADR 0021, ticket 47)."""

from io import BytesIO

import pytest
from docx import Document

from app.artifacts import MAX_OUTLINE_CHARS, Outline, UnreadableOutlineError
from app.artifacts.outline import read_outline


def word(*lines: str) -> bytes:
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    out = BytesIO()
    document.save(out)
    return out.getvalue()


async def test_a_word_outline_is_read_for_its_text() -> None:
    outline = await read_outline("deck plan.docx", word("1. Where Acme is today", "2. Pricing"))

    assert outline.filename == "deck plan.docx"
    assert "1. Where Acme is today" in outline.text
    assert "2. Pricing" in outline.text


async def test_the_name_is_cleaned_of_folders_and_hidden_characters() -> None:
    outline = await read_outline("../../plans/\u202eoutline.md", b"1. Today")

    assert outline == Outline("outline.md", "1. Today")


@pytest.mark.parametrize(
    ("filename", "content", "refusal"),
    [
        ("plan.csv", b"slide,title", "can't read “plan.csv” as an Outline"),
        ("plan.pdf", b"not a pdf at all", "plan.pdf"),
        ("plan.md", b"x" * (MAX_OUTLINE_CHARS + 1), "too long for an Outline: 20,001"),
    ],
)
async def test_a_file_that_cant_be_an_outline_is_refused_saying_why(
    filename: str, content: bytes, refusal: str
) -> None:
    with pytest.raises(UnreadableOutlineError, match=refusal):
        await read_outline(filename, content)
