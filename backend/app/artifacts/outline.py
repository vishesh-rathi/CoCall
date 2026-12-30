"""A Deck's Outline: the file a requester uploads to say which slides the deck has and in what
order (ADR 0021).

Only its text is kept. It is read in the Materials sandbox, as any uploaded file is, but never
indexed and never a Source: its figures don't count as supported.
"""

from pathlib import PurePath

from app.artifacts.model import Outline
from app.materials import (
    MB,
    MaterialLimits,
    UnreadableMaterialError,
    clean_filename,
    read_text_safely,
)

MAX_OUTLINE_BYTES = 5 * MB
MAX_OUTLINE_CHARS = 20_000
"""An Outline's text, at most: a plan of slides, not a document to write them from."""
OUTLINE_SUFFIXES = (".docx", ".pdf", ".pptx", ".md", ".txt")

_LIMITS = MaterialLimits(max_upload_bytes=MAX_OUTLINE_BYTES)


class UnreadableOutlineError(ValueError):
    """The file can't be taken as an Outline. Its message is for the requester."""


async def read_outline(filename: str, content: bytes) -> Outline:
    """The Outline in the file. Raises UnreadableOutlineError, worded for the requester, if it
    isn't a kind an Outline can be, can't be read, holds no text or holds too much."""
    name = clean_filename(filename)
    if PurePath(name).suffix.lower() not in OUTLINE_SUFFIXES:
        raise UnreadableOutlineError(
            f"CoCall can't read “{name}” as an Outline. Upload a Word, PDF, PowerPoint, text or "
            "Markdown file."
        )
    try:
        text = (await read_text_safely(name, content, _LIMITS)).strip()
    except UnreadableMaterialError as error:
        raise UnreadableOutlineError(str(error)) from error
    if not text:
        raise UnreadableOutlineError(
            f"“{name}” has no text CoCall can read. An Outline lists its slides in words."
        )
    if len(text) > MAX_OUTLINE_CHARS:
        raise UnreadableOutlineError(
            f"“{name}” is too long for an Outline: {len(text):,} characters, and an Outline "
            f"holds at most {MAX_OUTLINE_CHARS:,}. Keep it to each slide's title and what it "
            "should show."
        )
    return Outline(filename=name, text=text)
