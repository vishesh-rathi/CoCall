"""An in-memory Knowledge Base, faithful to the filters a search asks for unless told not to."""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

import anyio

from app.materials import (
    Chunk,
    Document,
    DocumentState,
    DocumentStatus,
    KnowledgeBaseError,
    MaterialId,
    MeetingMaterials,
)
from app.transcript.model import MeetingId


@dataclass
class _Stored:
    attributes: Mapping[str, str | bool]
    text: str


@dataclass
class FakeKnowledgeBase:
    state: DocumentState = DocumentState.INDEXED
    """What every document reports once ingested."""
    honours_filters: bool = True
    """False returns every indexed chunk, as if AWS ignored the filter: our boundary must hold."""
    failing: bool = False
    crashing: bool = False
    """Storing fails with an error the adapter didn't wrap, as an unexpected bug would."""
    statuses_failing_for: set[MaterialId] = field(default_factory=set[MaterialId])
    """Materials whose indexing status can't be read."""
    during_ingest: Callable[[], Awaitable[None]] | None = None
    """Runs while documents are being ingested, as something else happening meanwhile."""
    withdraw_failing: bool = False
    slow_originals: dict[MaterialId, anyio.Event] = field(
        default_factory=dict[MaterialId, anyio.Event]
    )
    """Stored files that can't be read back until their event is set, as a very large one."""
    erase_failing_for: set[MaterialId] = field(default_factory=set[MaterialId])
    """Materials whose files can't be erased, as S3 refusing a delete."""
    during_retrieval: Callable[[], Awaitable[None]] | None = None
    retrieval_failing: bool = False
    """Searches fail, as Bedrock throttling or down, while stored files stay readable."""
    chunk_chars: int | None = None
    """Each document comes back cut into chunks this long, as Bedrock chunks it; else whole."""
    originals: dict[MaterialId, bytes] = field(default_factory=dict[MaterialId, bytes])
    parts: dict[str, bytes] = field(default_factory=dict[str, bytes])
    indexed: dict[str, _Stored] = field(default_factory=dict[str, _Stored])
    ingests: int = 0
    queries: list[str] = field(default_factory=list[str])

    async def store_original(self, material_id: MaterialId, content: bytes) -> None:
        self._fail_if_asked()
        if self.crashing:
            raise RuntimeError("unexpected")
        self.originals[material_id] = content

    async def original(self, material_id: MaterialId) -> bytes:
        self._fail_if_asked()
        if material_id in self.slow_originals:
            await self.slow_originals[material_id].wait()
        if material_id not in self.originals:
            raise KnowledgeBaseError("AWS request failed: no such key")
        return self.originals[material_id]

    async def original_url(self, material_id: MaterialId, filename: str) -> str:
        return f"https://files.example/{material_id}/{filename}"

    async def ingest(self, documents: Sequence[Document]) -> None:
        self._fail_if_asked()
        if self.during_ingest is not None:
            await self.during_ingest()
        self.ingests += 1
        for document in documents:
            if document.content is not None:
                self.parts[document.id] = document.content
            text = self.parts[document.id].decode(errors="replace")
            self.indexed[document.id] = _Stored(document.attributes, text)

    async def statuses(self, document_ids: Sequence[str]) -> Mapping[str, DocumentStatus]:
        if any(id.startswith(f"{m}/") for m in self.statuses_failing_for for id in document_ids):
            raise KnowledgeBaseError("AWS request failed: throttled")
        return {
            id: DocumentStatus(self.state, "Bad page") for id in document_ids if id in self.indexed
        }

    async def withdraw(self, document_ids: Sequence[str]) -> None:
        if self.withdraw_failing:
            raise KnowledgeBaseError("AWS request failed: throttled")
        for id in document_ids:
            self.indexed.pop(id, None)

    async def erase(self, material_id: MaterialId) -> None:
        if material_id in self.erase_failing_for:
            raise KnowledgeBaseError("AWS request failed: access denied")
        self.originals.pop(material_id, None)
        for id in [id for id in self.parts if id.startswith(f"{material_id}/")]:
            del self.parts[id]

    async def retrieve(
        self,
        query: str,
        *,
        meeting_id: MeetingId,
        material_ids: Collection[MaterialId],
        shareable_only: bool,
        limit: int,
    ) -> list[Chunk]:
        self.queries.append(query)
        if self.retrieval_failing:
            raise KnowledgeBaseError("AWS request failed: throttled")
        wanted = {str(id) for id in material_ids}
        chunks = [
            Chunk(id, text)
            for id, stored in self.indexed.items()
            if not self.honours_filters
            or (
                stored.attributes["meeting_id"] == str(meeting_id)
                and stored.attributes["material_id"] in wanted
                and (stored.attributes["shareable"] or not shareable_only)
            )
            for text in self._chunks(stored.text)
        ][:limit]
        if self.during_retrieval:
            await self.during_retrieval()
        return chunks

    def _chunks(self, text: str) -> list[str]:
        size = self.chunk_chars or max(len(text), 1)
        return [text[start : start + size] for start in range(0, len(text), size)] or [text]

    def _fail_if_asked(self) -> None:
        if self.failing:
            raise KnowledgeBaseError("AWS request failed: throttled")


async def follow_screening(
    service: MeetingMaterials, meeting_id: MeetingId, within_s: float = 5.0
) -> None:
    """Rounds of screening Materials, until every one of the meeting's is screened or
    `within_s` pass."""
    async with anyio.create_task_group() as group:
        group.start_soon(service.follow_screening, 0.01)
        for _ in range(int(within_s / 0.01)):
            if all(m.screened for m in await service.of_meeting(meeting_id)):
                break
            await anyio.sleep(0.01)
        group.cancel_scope.cancel()
