"""The export as a downloadable file in the format the reader chose."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.core.ist import IST
from app.export.markdown import to_markdown
from app.export.model import TranscriptExport
from app.export.pdf import to_pdf
from app.export.word import to_docx


def file_name(meeting_id: UUID, created_at: datetime) -> str:
    """The download's name without extension: the meeting's day as in India, and its id's head
    to tell two meetings of a day apart. No more of the meeting than that."""
    return f"meeting-transcription-{created_at.astimezone(IST):%d-%b-%Y}-{meeting_id.hex[:8]}"


class ExportFormat(StrEnum):
    MARKDOWN = "markdown"
    DOCX = "docx"
    PDF = "pdf"


@dataclass(frozen=True, slots=True)
class ExportFile:
    content: bytes
    filename: str
    media_type: str


_RENDERERS: dict[ExportFormat, tuple[str, str, Callable[[TranscriptExport], bytes]]] = {
    ExportFormat.PDF: ("pdf", "application/pdf", to_pdf),
    ExportFormat.DOCX: (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        to_docx,
    ),
    ExportFormat.MARKDOWN: ("md", "text/markdown; charset=utf-8", to_markdown),
}


def export_file(export: TranscriptExport, export_format: ExportFormat, name: str) -> ExportFile:
    """`export` rendered as `export_format`, named `name` plus the format's extension.

    CPU-bound (fonts, layout): run it off the event loop.
    """
    extension, media_type, render = _RENDERERS[export_format]
    return ExportFile(render(export), f"{name}.{extension}", media_type)
