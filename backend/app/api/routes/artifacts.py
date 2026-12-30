"""Artifacts: requested by the Owner or a Delegate in the Panel, written in the background, and
shared with everyone who may see the meeting (ADR 0019); revised as new Versions, deleted to the
Trash or for good, and restored. Status changes reach the Panel over the live websocket as
`artifact` messages."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.api.deps import CurrentUser, ServicesDep, VisibleMeeting
from app.api.errors import too_large, too_many, wait_for
from app.artifacts import (
    MAX_OUTLINE_BYTES,
    MAX_OUTLINE_CHARS,
    MAX_VERSIONS,
    Artifact,
    ArtifactFileError,
    ArtifactInProgressError,
    ArtifactKind,
    ArtifactNotFoundError,
    ArtifactRateLimitedError,
    ArtifactRequest,
    Column,
    ColumnType,
    DeckTheme,
    DeckThemes,
    Length,
    NothingToReviseError,
    Outline,
    PresetTheme,
    Source,
    ThemeNotFoundError,
    TooManyOutlinesError,
    TooManyVersionsError,
    UnreadableOutlineError,
    UploadedTheme,
    VersionStatus,
)
from app.core.audit import TRASH_RETENTION

log = logging.getLogger(__name__)

MAX_REQUEST_CHARS = 500

RequestText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_REQUEST_CHARS)
]


MAX_OPTIONS = 30

ColumnName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\[\]{}]+$"),
]
"""A column's header: no brackets or braces, which formulas refer to columns with."""
ColumnDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]
OptionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class ColumnBody(BaseModel):
    name: ColumnName
    type: ColumnType
    description: ColumnDescription
    """What the column holds and how to fill it."""
    options: Annotated[list[OptionText], Field(max_length=MAX_OPTIONS)] = []
    """An Enum's only values; ignored for any other type."""

    @model_validator(mode="after")
    def _options_fit_the_type(self) -> "ColumnBody":
        if self.type is not ColumnType.ENUM:
            self.options = []
            return self
        if len({option.casefold() for option in self.options}) != len(self.options):
            raise ValueError(f"“{self.name}” lists an option twice.")
        if len(self.options) < 2:
            raise ValueError(f"Give “{self.name}” at least two options.")
        return self

    def to_column(self) -> Column:
        return Column(
            name=self.name,
            type=self.type,
            description=self.description,
            options=tuple(self.options),
        )


class OutlineBody(BaseModel):
    """A Deck's Outline, as `POST …/artifacts/outlines` read it."""

    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_OUTLINE_CHARS)
    ]

    def to_outline(self) -> Outline:
        return Outline(filename=self.filename, text=self.text)


class OutlineView(BaseModel):
    filename: str
    text: str
    """What CoCall read: sent back as is with the Deck's request."""


class ArtifactRequestBody(BaseModel):
    kind: ArtifactKind
    request: RequestText
    length: Length | None = None
    """How long a document or deck should be: required for them, unless a Deck has an Outline,
    which then sets its slides. A Spreadsheet has no length: the sources decide its rows."""
    sources: Annotated[set[Source], Field(min_length=1)]
    columns: list[ColumnBody] = []
    """A Spreadsheet's columns, in order: at least one; none for any other kind."""
    outline: OutlineBody | None = None
    """A Deck's Outline, if one was uploaded; ignored for any other kind."""
    theme: Annotated[str, StringConstraints(max_length=64)] | None = None
    """A Deck's Theme: a Preset's key or one of the requester's uploaded Themes' ids; the
    default Preset without one. Ignored for any other kind."""

    @model_validator(mode="after")
    def _columns_fit_the_kind(self) -> "ArtifactRequestBody":
        if self.kind is not ArtifactKind.DECK:
            self.outline = None
            self.theme = None
        if self.kind is not ArtifactKind.SPREADSHEET:
            if self.length is None and self.outline is None:
                raise ValueError("Say how long it should be.")
            self.columns = []
            return self
        self.length = None
        if not self.columns:
            raise ValueError("Add at least one column.")
        names = [column.name.casefold() for column in self.columns]
        if len(set(names)) != len(names):
            raise ValueError("Two columns have the same name.")
        return self


class RevisionBody(BaseModel):
    change: RequestText
    """What to change, in the requester's words."""


class VersionView(BaseModel, from_attributes=True):
    number: int
    status: VersionStatus
    title: str | None
    failure: str | None
    """Why it failed, as a sentence to show."""
    unsupported_figures: int
    """Figures in the file found in none of its sources, each flagged in the file."""
    created_at: datetime
    finished_at: datetime | None
    change: str | None
    """What a Revision asked to change; None for Version 1."""
    drew_on_removed_material: bool
    """It cites a Material deleted since: unchanged, but its sources can't be checked here."""


class ColumnView(BaseModel, from_attributes=True):
    name: str
    type: ColumnType
    description: str
    options: list[str]


class ThemeChoiceView(BaseModel):
    key: str
    name: str

    @classmethod
    def of(cls, theme: DeckTheme) -> "ThemeChoiceView":
        match theme:
            case PresetTheme(key=key):
                return cls(key=key, name=DeckThemes.name_of(theme))
            case UploadedTheme(id=theme_id, name=name):
                return cls(key=str(theme_id), name=name)


class ArtifactView(BaseModel):
    id: UUID
    kind: ArtifactKind
    request: str
    length: Length
    sources: list[Source]
    columns: list[ColumnView]
    """A Spreadsheet's columns, in order; empty for any other kind."""
    outline: str | None
    """The name of a Deck's Outline file; None without one."""
    theme: ThemeChoiceView | None
    """A Deck's Theme; None for any other kind."""
    requested_by: str
    created_at: datetime
    versions: list[VersionView]
    """Newest first."""
    revisable: bool
    """Whether a Revision may be asked for: a Version is Ready, none is being written, and
    there is room for another."""
    purge_at: datetime | None
    """When one in the Trash is purged for good."""

    @classmethod
    def of(cls, artifact: Artifact) -> "ArtifactView":
        return cls(
            id=artifact.id,
            kind=artifact.request.kind,
            request=artifact.request.request,
            length=artifact.request.length,
            sources=sorted(artifact.request.sources),
            columns=[ColumnView.model_validate(c) for c in artifact.request.columns],
            outline=artifact.request.outline.filename if artifact.request.outline else None,
            theme=ThemeChoiceView.of(artifact.request.theme) if artifact.request.theme else None,
            requested_by=artifact.requested_by,
            created_at=artifact.created_at,
            versions=[VersionView.model_validate(v) for v in reversed(artifact.versions)],
            revisable=not artifact.in_progress
            and artifact.last_ready() is not None
            and len(artifact.versions) < MAX_VERSIONS,
            purge_at=artifact.deleted_at and artifact.deleted_at + TRASH_RETENTION,
        )


router = APIRouter(prefix="/meetings")

NOT_FOUND = "This Artifact couldn't be found. It may have been deleted."
IN_PROGRESS = "CoCall is already writing one for this meeting. Please wait for it to finish."
STILL_WRITING = "CoCall is still writing this one. Please wait for it to finish."
FILE_STORAGE_DOWN = "CoCall couldn't reach its file storage just now. Please try again in a minute."


@contextmanager
def _refusals(*, not_found: str = NOT_FOUND, in_progress: str = IN_PROGRESS) -> Generator[None]:
    """What `Artifacts` refuses, worded for the person who asked."""
    try:
        yield
    except ArtifactNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, not_found) from error
    except ArtifactInProgressError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, in_progress) from error
    except TooManyVersionsError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This one has {MAX_VERSIONS} versions, the most it can have. "
            "Ask for a new one with what you'd like instead.",
        ) from error
    except NothingToReviseError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "There's no finished version to revise yet. Please try creating it again.",
        ) from error
    except ArtifactRateLimitedError as error:
        raise too_many(
            error,
            "You've asked for as many as CoCall writes in an hour. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error


@contextmanager
def _file_storage(failed: str) -> Generator[None]:
    """502 when S3 can't be reached or refuses, logged as what `failed`."""
    try:
        yield
    except ArtifactFileError as error:
        log.warning("%s: %s", failed, error)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, FILE_STORAGE_DOWN) from error


@router.get("/{meeting_id}/artifacts")
async def list_artifacts(meeting: VisibleMeeting, services: ServicesDep) -> list[ArtifactView]:
    """Every Artifact of the meeting, newest first."""
    return [ArtifactView.of(a) for a in await services.artifacts.of_meeting(meeting.id)]


@router.post("/{meeting_id}/artifacts", status_code=status.HTTP_201_CREATED)
async def request_artifact(
    meeting: VisibleMeeting, body: ArtifactRequestBody, user: CurrentUser, services: ServicesDep
) -> ArtifactView:
    """Queue an Artifact; it is written in the background and its progress pushed live."""
    theme = None
    if body.kind is ArtifactKind.DECK:
        try:
            theme = await services.deck_themes.choose(user.id, body.theme)
        except ThemeNotFoundError as error:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "That theme isn't available any more. Choose another and try again.",
            ) from error
    request = ArtifactRequest(
        kind=body.kind,
        request=body.request,
        # Stored for every kind; never read for a Spreadsheet, whose sources set its rows, or
        # a Deck with an Outline, which sets its slides.
        length=body.length or Length.STANDARD,
        sources=frozenset(body.sources),
        columns=tuple(column.to_column() for column in body.columns),
        outline=body.outline.to_outline() if body.outline else None,
        theme=theme,
    )
    with _refusals():
        artifact = await services.artifacts.request(
            meeting.id, request, requested_by_id=user.id, requested_by=user.name or user.email
        )
    return ArtifactView.of(artifact)


@router.post("/{meeting_id}/artifacts/outlines")
async def read_deck_outline(
    _meeting: VisibleMeeting,
    file: Annotated[UploadFile, File()],
    user: CurrentUser,
    services: ServicesDep,
) -> OutlineView:
    """The text of a Deck's Outline, read as any upload is but kept nowhere: the Panel sends it
    back with the Deck's request (ADR 0021)."""
    content = await file.read(MAX_OUTLINE_BYTES + 1)
    if len(content) > MAX_OUTLINE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large(MAX_OUTLINE_BYTES))
    try:
        outline = await services.artifacts.read_outline(
            user.id, file.filename or "outline.txt", content
        )
    except TooManyOutlinesError as error:
        raise too_many(
            error,
            "You've uploaded as many Outlines as CoCall reads in an hour. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    except UnreadableOutlineError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return OutlineView(filename=outline.filename, text=outline.text)


@router.get("/{meeting_id}/artifacts/trash")
async def list_trashed_artifacts(
    meeting: VisibleMeeting, services: ServicesDep
) -> list[ArtifactView]:
    """What can still be restored, most recently deleted first."""
    return [ArtifactView.of(a) for a in await services.artifacts.trashed(meeting.id)]


@router.post("/{meeting_id}/artifacts/{artifact_id}/revisions", status_code=status.HTTP_201_CREATED)
async def revise_artifact(
    meeting: VisibleMeeting,
    artifact_id: UUID,
    body: RevisionBody,
    user: CurrentUser,
    services: ServicesDep,
) -> ArtifactView:
    """Queue the next Version, rewritten from the latest Ready one to make the change."""
    with _refusals():
        artifact = await services.artifacts.revise(
            meeting.id, artifact_id, body.change, requested_by_id=user.id
        )
    return ArtifactView.of(artifact)


@router.delete("/{meeting_id}/artifacts/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_artifact(
    meeting: VisibleMeeting,
    artifact_id: UUID,
    user: CurrentUser,
    services: ServicesDep,
    permanently: bool = False,
) -> None:
    """Every Version to the Trash, or purged at once `permanently` (one in the Trash too)."""
    with (
        _refusals(in_progress=STILL_WRITING),
        _file_storage(f"Couldn't erase Artifact {artifact_id}'s files"),
    ):
        await services.artifacts.delete(
            meeting.id, artifact_id, by=user.email, permanently=permanently
        )
    services.panel_changes.publish(meeting.id, "artifacts_changed")


@router.post("/{meeting_id}/artifacts/{artifact_id}/restore")
async def restore_artifact(
    meeting: VisibleMeeting, artifact_id: UUID, services: ServicesDep
) -> ArtifactView:
    with _refusals():
        artifact = await services.artifacts.restore(meeting.id, artifact_id)
    services.panel_changes.publish(meeting.id, "artifacts_changed")
    return ArtifactView.of(artifact)


@router.get("/{meeting_id}/artifacts/{artifact_id}/versions/{number}/file")
async def download_version(
    meeting: VisibleMeeting, artifact_id: UUID, number: int, services: ServicesDep
) -> RedirectResponse:
    """A Ready Version's file, through a short-lived link."""
    with (
        _refusals(not_found="This file couldn't be found. It may not be ready yet."),
        _file_storage(f"Couldn't link Artifact {artifact_id} v{number}"),
    ):
        url = await services.artifacts.file_url(meeting.id, artifact_id, number)
    return RedirectResponse(url, status.HTTP_307_TEMPORARY_REDIRECT)
