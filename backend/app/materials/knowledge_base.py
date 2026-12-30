"""What Materials need from the Knowledge Base and file store (ADR 0010); `aws` implements it."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.materials.model import MaterialId
from app.transcript.model import MeetingId

type Attribute = str | bool


class KnowledgeBaseError(RuntimeError):
    """The Knowledge Base or file store refused or failed a request."""


@dataclass(frozen=True, slots=True)
class Document:
    """One searchable part of a Material. `content` None re-ingests the part already stored,
    with new `attributes`."""

    id: str
    attributes: Mapping[str, Attribute]
    content: bytes | None = None
    content_type: str = "text/plain"


class DocumentState(StrEnum):
    INDEXING = "indexing"
    INDEXED = "indexed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class DocumentStatus:
    state: DocumentState
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Chunk:
    document_id: str
    text: str


class KnowledgeBase(Protocol):
    async def store_original(self, material_id: MaterialId, content: bytes) -> None: ...

    async def original(self, material_id: MaterialId) -> bytes:
        """The uploaded file, as stored."""
        ...

    async def original_url(self, material_id: MaterialId, filename: str) -> str:
        """A short-lived link that downloads the uploaded file."""
        ...

    async def ingest(self, documents: Sequence[Document]) -> None: ...

    async def statuses(self, document_ids: Sequence[str]) -> Mapping[str, DocumentStatus]: ...

    async def withdraw(self, document_ids: Sequence[str]) -> None:
        """Out of the Knowledge Base; the stored files stay, for a restore."""
        ...

    async def erase(self, material_id: MaterialId) -> None:
        """The Material's stored files, for good."""
        ...

    async def retrieve(
        self,
        query: str,
        *,
        meeting_id: MeetingId,
        material_ids: Collection[MaterialId],
        shareable_only: bool,
        limit: int,
    ) -> list[Chunk]: ...
