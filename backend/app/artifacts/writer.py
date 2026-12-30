"""The writers: each drafts an Artifact's content, then lays it out as a file off the event
loop. `KindWriter` hands each Artifact to the writer of its kind."""

import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from typing import Protocol

import anyio.to_thread

from app.artifacts.deck_drafting import DeckDrafter
from app.artifacts.docx import to_docx
from app.artifacts.drafting import Draft, Drafter
from app.artifacts.model import (
    Artifact,
    ArtifactKind,
    ArtifactWriter,
    ArtifactWriteRefusedError,
    DeckTheme,
    Revision,
    WrittenArtifact,
)
from app.artifacts.pptx import to_pptx
from app.artifacts.sheet_drafting import SheetDrafter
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


class DraftWriter:
    """Drafts an Artifact with `drafter`, then lays it out with `render` as a file named with
    `extension`."""

    def __init__(
        self, drafter: Drafts, render: Render, extension: str, meeting_name: MeetingName
    ) -> None:
        self._drafter = drafter
        self._render = render
        self._extension = extension
        self._meeting_name = meeting_name

    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        meeting = await self._meeting_name(artifact.meeting_id)
        draft = await self._drafter.draft(artifact, revision, meeting=meeting)
        content = await anyio.to_thread.run_sync(self._render, artifact, draft, meeting)
        number = artifact.latest.number
        return WrittenArtifact(
            title=draft.title,
            filename=file_name(meeting, draft.title, artifact, number, self._extension),
            content=content,
            unsupported_figures=draft.unsupported_figures,
            blocks=draft.blocks,
            passages=draft.passages,
        )


def document_writer(drafter: Drafter, meeting_name: MeetingName) -> DraftWriter:
    return DraftWriter(drafter, to_docx, "docx", meeting_name)


def spreadsheet_writer(drafter: SheetDrafter, meeting_name: MeetingName) -> DraftWriter:
    return DraftWriter(drafter, to_xlsx, "xlsx", meeting_name)


type Templates = Callable[[DeckTheme | None], Awaitable[DeckTemplate]]
"""What a Deck in a Theme is drawn on (`DeckThemes.template`)."""


class DeckWriter:
    """Drafts a Deck, then lays it out in its Theme (ADR 0022): the Theme is found first, so
    a Revision is laid out as its Version 1 was."""

    def __init__(
        self, drafter: DeckDrafter, meeting_name: MeetingName, templates: Templates
    ) -> None:
        self._drafter = drafter
        self._meeting_name = meeting_name
        self._templates = templates

    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        template = await self._templates(artifact.request.theme)
        render = partial(to_pptx, template=template)
        writer = DraftWriter(self._drafter, render, "pptx", self._meeting_name)
        return await writer.write(artifact, revision)


def deck_writer(
    drafter: DeckDrafter, meeting_name: MeetingName, templates: Templates
) -> DeckWriter:
    return DeckWriter(drafter, meeting_name, templates)


class KindWriter:
    """Writes each Artifact with the writer of its kind."""

    def __init__(self, writers: Mapping[ArtifactKind, ArtifactWriter]) -> None:
        self._writers = dict(writers)

    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        writer = self._writers.get(artifact.request.kind)
        if writer is None:
            raise ArtifactWriteRefusedError(f"CoCall can't make a {artifact.request.kind} yet.")
        return await writer.write(artifact, revision)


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
