"""The one `ArtifactWriter`: each Artifact is drafted by the drafter of its kind, then laid out as
that kind's file off the event loop."""

import re
import unicodedata
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

import anyio.to_thread

from app.artifacts.blocks import printable
from app.artifacts.docx import to_docx
from app.artifacts.drafting import Draft
from app.artifacts.model import (
    Artifact,
    ArtifactKind,
    ArtifactRequest,
    DeckTheme,
    Revision,
    WrittenArtifact,
)
from app.artifacts.pptx import to_pptx
from app.artifacts.themes import DeckTemplate
from app.artifacts.xlsx import to_xlsx
from app.core.ist import IST
from app.core.meeting_lookups import MeetingName

_MAX_PART_CHARS = 60


type Render = Callable[[Artifact, Draft, str], bytes]
"""Lays a draft out as a file's bytes, given the meeting's name. CPU-bound."""


class Drafts(Protocol):
    """Drafts one kind of Artifact: Version 1 from its request, or the next from a Revision."""

    async def draft(
        self, artifact: Artifact, revision: Revision | None = None, *, meeting: str = ""
    ) -> Draft: ...


type Templates = Callable[[DeckTheme | None], Awaitable[DeckTemplate]]
"""What a Deck in a Theme is drawn on (`DeckThemes.template`)."""


class DraftingWriter:
    def __init__(
        self,
        meeting_name: MeetingName,
        templates: Templates,
        *,
        document: Drafts,
        spreadsheet: Drafts,
        deck: Drafts,
    ) -> None:
        self._meeting_name = meeting_name
        self._templates = templates
        self._document = document
        self._spreadsheet = spreadsheet
        self._deck = deck

    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        drafter, render, extension = await self._of(artifact.request)
        # A control character in the Owner's client name would leave no file openable.
        meeting = printable(await self._meeting_name(artifact.meeting_id))
        draft = await drafter.draft(artifact, revision, meeting=meeting)
        content = await anyio.to_thread.run_sync(render, artifact, draft, meeting)
        number = artifact.latest.number
        return WrittenArtifact(
            title=draft.title,
            filename=file_name(meeting, draft.title, artifact, number, extension),
            content=content,
            unsupported_figures=draft.unsupported_figures,
            blocks=draft.blocks,
            passages=draft.passages,
        )

    async def _of(self, request: ArtifactRequest) -> tuple[Drafts, Render, str]:
        """The drafter, renderer and file extension of the request's kind."""
        match request.kind:
            case ArtifactKind.DOCUMENT:
                return self._document, to_docx, "docx"
            case ArtifactKind.SPREADSHEET:
                return self._spreadsheet, to_xlsx, "xlsx"
            case ArtifactKind.DECK:
                # ADR 0022: a Revision is laid out in its Version 1's Theme.
                template = await self._templates(request.theme)
                return self._deck, partial(to_pptx, template=template), "pptx"


def file_name(
    meeting: str, title: str, artifact: Artifact, number: int = 1, extension: str = "docx"
) -> str:
    """ "Acme Logistics", "Follow-up" → "acme-logistics-follow-up-14-Dec-2026.docx": safe in any
    file system. A title that already names the meeting doesn't name it twice; a Version after
    the first ends "-v2" and so on, so downloads of each keep apart."""
    day = artifact.created_at.astimezone(IST).strftime("%d-%b-%Y")
    meeting_part, title_part = _slug(meeting), _slug(title)
    if meeting_part and meeting_part in title_part:
        meeting_part = ""
    parts = [part for part in (meeting_part, title_part) if part]
    suffix = f"-v{number}" if number > 1 else ""
    return f"{'-'.join(parts) or 'document'}-{day}{suffix}.{extension}"


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.casefold()).strip("-")
    return slug[:_MAX_PART_CHARS].rstrip("-")
