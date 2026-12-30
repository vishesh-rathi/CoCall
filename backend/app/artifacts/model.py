from collections.abc import Sequence, Set
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.artifacts.blocks import Block
from app.materials import Passage
from app.transcript.model import MeetingId

type ArtifactId = UUID


class ArtifactKind(StrEnum):
    DOCUMENT = "document"
    SPREADSHEET = "spreadsheet"
    DECK = "deck"


class Length(StrEnum):
    """How long the requester wants the Artifact, asked up front (ADR 0019)."""

    SHORT = "short"
    STANDARD = "standard"
    DETAILED = "detailed"


class Source(StrEnum):
    """What an Artifact may draw on; Internal Materials only when ticked."""

    TRANSCRIPT = "transcript"
    SHAREABLE = "shareable"
    INTERNAL = "internal"


class ColumnType(StrEnum):
    """What a Spreadsheet column holds, as the requester defines it."""

    TEXT = "text"
    NUMBER = "number"
    CURRENCY = "currency"
    PERCENTAGE = "percentage"
    DATE = "date"
    BOOLEAN = "boolean"
    """Yes or No."""
    ENUM = "enum"
    """One of the column's `options`."""


@dataclass(frozen=True, slots=True)
class Column:
    """One column the requester wants in a Spreadsheet, in order: its header, what it holds and
    how to fill it. The model decides whether a formula computes it."""

    name: str
    type: ColumnType
    description: str
    options: tuple[str, ...] = ()
    """The only values an Enum column may hold; empty for any other type."""

    @property
    def choices(self) -> tuple[str, ...]:
        """All a cell may hold: an Enum's options, Yes or No; empty where anything may go."""
        return ("Yes", "No") if self.type is ColumnType.BOOLEAN else self.options


@dataclass(frozen=True, slots=True)
class Outline:
    """A Deck's structure as the requester uploaded it: which slides, in what order. An
    instruction, never a Source (ADR 0021)."""

    filename: str
    text: str


type ThemeId = UUID

DEFAULT_THEME = "boardroom"
"""The Preset a Deck is laid out in when none is chosen, and every Deck requested before Themes
were: CoCall's own navy and teal."""


@dataclass(frozen=True, slots=True)
class PresetTheme:
    """A Deck Theme that ships with CoCall, by its key (ADR 0022)."""

    key: str


@dataclass(frozen=True, slots=True)
class UploadedTheme:
    """A Deck Theme someone uploaded, and its name as it was when the Deck was requested."""

    id: ThemeId
    name: str


type DeckTheme = PresetTheme | UploadedTheme
"""Which Theme a Deck is laid out in, kept for its Revisions too."""


class VersionStatus(StrEnum):
    QUEUED = "queued"
    WRITING = "writing"
    READY = "ready"
    FAILED = "failed"


IN_PROGRESS = frozenset({VersionStatus.QUEUED, VersionStatus.WRITING})


@dataclass(frozen=True, slots=True)
class ArtifactRequest:
    kind: ArtifactKind
    request: str
    """What it should be, in the requester's words."""
    length: Length
    """A document's or deck's; a Spreadsheet ignores it, as its sources decide its rows, and so
    does a Deck with an Outline."""
    sources: Set[Source]
    columns: tuple[Column, ...] = ()
    """A Spreadsheet's columns, in order; empty for any other kind."""
    outline: Outline | None = None
    """A Deck's Outline, if one was uploaded: it then sets the slides, not `length`."""
    theme: DeckTheme | None = None
    """A Deck's Theme; None for any other kind."""


@dataclass(frozen=True, slots=True)
class Version:
    number: int
    status: VersionStatus
    created_at: datetime
    finished_at: datetime | None = None
    title: str | None = None
    filename: str | None = None
    unsupported_figures: int = 0
    failure: str | None = None
    """Why it failed, in a sentence the requester can act on."""
    change: str | None = None
    """What a Revision asked to change; None for Version 1."""
    cited_materials: frozenset[UUID] = frozenset()
    """The Materials its blocks cite."""
    drew_on_removed_material: bool = False
    """One of `cited_materials` has since been deleted: the Version is unchanged, but its
    sources can no longer be checked in CoCall (ADR 0019)."""


@dataclass(frozen=True, slots=True)
class Artifact:
    id: ArtifactId
    meeting_id: MeetingId
    requested_by: str
    request: ArtifactRequest
    created_at: datetime
    versions: tuple[Version, ...]
    """Oldest first."""
    deleted_at: datetime | None = None
    """When it went to the Trash; None while it is listed."""
    deleted_by: str | None = None

    @property
    def latest(self) -> Version:
        return self.versions[-1]

    @property
    def in_progress(self) -> bool:
        return self.latest.status in IN_PROGRESS

    def version(self, number: int) -> Version | None:
        return next((v for v in self.versions if v.number == number), None)

    def last_ready(self, before: int | None = None) -> Version | None:
        """The newest Ready Version, or the newest before Version `before`."""
        ready = [
            v
            for v in self.versions
            if v.status is VersionStatus.READY and (before is None or v.number < before)
        ]
        return ready[-1] if ready else None


@dataclass(frozen=True, slots=True)
class Revision:
    """What a Revision is written from: the Version it revises and the change asked for."""

    change: str
    revises: int
    """The number of the Version it starts from."""
    blocks: tuple[Block, ...]
    passages: tuple[Passage, ...]
    """What that Version drew on, numbered P1, P2… as its blocks cite them."""
    requested_at: datetime


@dataclass(frozen=True, slots=True)
class WrittenArtifact:
    """What a writer made of a request: the file and what the Panel shows of it."""

    title: str
    filename: str
    content: bytes
    unsupported_figures: int = 0
    blocks: tuple[Block, ...] = ()
    passages: tuple[Passage, ...] = ()
    """What was retrieved, numbered P1, P2… in order, as the blocks cite them."""


class ArtifactWriteRefusedError(RuntimeError):
    """The writer won't write this Artifact, for a reason the requester can act on: the
    message is shown."""


class ArtifactWriter(Protocol):
    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        """Version 1 from the request, or with `revision` the next Version from the one it
        revises. Raises ArtifactWriteRefusedError with a reason to show, anything else on
        failure; the Version is then Failed."""
        ...


class ArtifactFiles(Protocol):
    """Where each Version's file is kept: S3 in production (`aws.S3ArtifactFiles`)."""

    async def store(self, artifact_id: ArtifactId, number: int, content: bytes) -> None: ...

    async def url(self, artifact_id: ArtifactId, number: int, filename: str) -> str:
        """A short-lived link that downloads the file under `filename`."""
        ...

    async def erase(self, artifact_id: ArtifactId, numbers: Sequence[int]) -> None:
        """The Versions' files, for good; a file already gone is no error."""
        ...


class ArtifactFileError(RuntimeError):
    """The file store refused or failed a request."""
