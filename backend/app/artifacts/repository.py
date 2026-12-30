"""Artifacts and their Versions in Postgres; the files themselves are kept by `ArtifactFiles`."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import (
    BigInteger,
    DateTime,
    Identity,
    Select,
    String,
    cast,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, Mapped, defer, mapped_column
from sqlalchemy.sql.functions import Function

from app.artifacts.blocks import Block, cited_passages
from app.artifacts.model import (
    DEFAULT_THEME,
    IN_PROGRESS,
    Artifact,
    ArtifactId,
    ArtifactKind,
    ArtifactRequest,
    Column,
    DeckTheme,
    Length,
    Outline,
    PresetTheme,
    Revision,
    Source,
    UploadedTheme,
    Version,
    VersionStatus,
    WrittenArtifact,
)
from app.core.audit import purge
from app.core.db import Base, SessionFactory, writing_for_meeting
from app.materials import Passage
from app.transcript.model import MeetingId

# The foreign keys to meetings and users exist in the migrations; the ORM leaves them out so that
# artifacts depends on neither module.

_COLUMN = TypeAdapter(Column)
_PASSAGE = TypeAdapter(Passage)
"""A Version keeps a copy of what was retrieved, untouched by a Material's purge."""


class _ArtifactRow(Base):
    __tablename__ = "artifacts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[MeetingId]
    requested_by_id: Mapped[UUID | None]
    requested_by: Mapped[str]
    kind: Mapped[str]
    request: Mapped[str]
    length: Mapped[str]
    sources: Mapped[list[str]] = mapped_column(ARRAY(String))
    columns: Mapped[list[dict[str, object]]] = mapped_column(JSONB, server_default="[]")
    outline_filename: Mapped[str | None]
    outline_text: Mapped[str | None]
    theme_preset: Mapped[str | None]
    theme_id: Mapped[UUID | None]
    theme_name: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(String(320))


class _VersionRow(Base):
    __tablename__ = "artifact_versions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    artifact_id: Mapped[UUID]
    number: Mapped[int]
    status: Mapped[str]
    failure: Mapped[str | None]
    change: Mapped[str | None]
    title: Mapped[str | None]
    filename: Mapped[str | None]
    unsupported_figures: Mapped[int] = mapped_column(server_default="0")
    blocks: Mapped[list[dict[str, object]] | None] = mapped_column(JSONB)
    passages: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def to_version(self, sources: Sequence[str], materials: Sequence[str]) -> Version:
        """`sources` are those the blocks cite; `materials` each passage's Material, in order."""
        return Version(
            number=self.number,
            status=VersionStatus(self.status),
            created_at=self.created_at,
            finished_at=self.finished_at,
            title=self.title,
            filename=self.filename,
            unsupported_figures=self.unsupported_figures,
            failure=self.failure,
            change=self.change,
            cited_materials=frozenset(map(UUID, cited_passages(materials, set(sources)))),
        )

    def to_revision(self, change: str, requested_at: datetime) -> Revision:
        return Revision(
            change=change,
            revises=self.number,
            blocks=tuple(Block.model_validate(block) for block in self.blocks or []),
            passages=tuple(_PASSAGE.validate_python(p) for p in self.passages or []),
            requested_at=requested_at,
        )


class ArtifactRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add(
        self,
        meeting_id: MeetingId,
        request: ArtifactRequest,
        *,
        requested_by_id: UUID,
        requested_by: str,
    ) -> Artifact:
        """A new Artifact with its first Version Queued. Raises MeetingGoneError if the meeting
        was deleted meanwhile."""
        artifact = _ArtifactRow(
            id=uuid4(),
            meeting_id=meeting_id,
            requested_by_id=requested_by_id,
            requested_by=requested_by,
            kind=request.kind.value,
            request=request.request,
            length=request.length.value,
            sources=sorted(source.value for source in request.sources),
            columns=[_COLUMN.dump_python(column, mode="json") for column in request.columns],
            outline_filename=request.outline.filename if request.outline else None,
            outline_text=request.outline.text if request.outline else None,
            **_stored_theme(request.theme),
        )
        async with writing_for_meeting(self._session_factory, meeting_id) as session:
            session.add(artifact)
            await session.flush()
            session.add(
                _VersionRow(artifact_id=artifact.id, number=1, status=VersionStatus.QUEUED.value)
            )
        return await self._found(meeting_id, artifact.id)

    async def add_revision(
        self, meeting_id: MeetingId, artifact_id: ArtifactId, change: str
    ) -> Artifact:
        """The Artifact's next Version, Queued, asking for `change`. Raises MeetingGoneError if
        the meeting was deleted meanwhile."""
        async with writing_for_meeting(self._session_factory, meeting_id) as session:
            latest = await session.scalar(
                select(func.max(_VersionRow.number)).where(_VersionRow.artifact_id == artifact_id)
            )
            session.add(
                _VersionRow(
                    artifact_id=artifact_id,
                    number=(latest or 0) + 1,
                    status=VersionStatus.QUEUED.value,
                    change=change,
                )
            )
        return await self._found(meeting_id, artifact_id)

    async def revision(self, artifact: Artifact) -> Revision | None:
        """What the latest Version, a Revision, is written from: the Ready Version before it.
        None for Version 1, or with nothing Ready to start from."""
        latest = artifact.latest
        base = artifact.last_ready(before=latest.number)
        if latest.change is None or base is None:
            return None
        query = select(_VersionRow).where(
            _VersionRow.artifact_id == artifact.id, _VersionRow.number == base.number
        )
        async with self._session_factory() as session:
            row = (await session.execute(query)).scalar_one()
        return row.to_revision(latest.change, latest.created_at)

    async def exists(self, artifact_id: ArtifactId) -> bool:
        query = select(_ArtifactRow.id).where(_ArtifactRow.id == artifact_id)
        async with self._session_factory() as session:
            return await session.scalar(query) is not None

    async def get(
        self, meeting_id: MeetingId, artifact_id: ArtifactId, *, include_deleted: bool = False
    ) -> Artifact | None:
        query = select(_ArtifactRow).where(
            _ArtifactRow.meeting_id == meeting_id, _ArtifactRow.id == artifact_id
        )
        if not include_deleted:
            query = query.where(_ArtifactRow.deleted_at.is_(None))
        found = await self._artifacts(query)
        return found[0] if found else None

    async def of_meeting(self, meeting_id: MeetingId) -> list[Artifact]:
        """Newest first, leaving out those in the Trash."""
        query = (
            select(_ArtifactRow)
            .where(_ArtifactRow.meeting_id == meeting_id, _ArtifactRow.deleted_at.is_(None))
            .order_by(_ArtifactRow.created_at.desc(), _ArtifactRow.id)
        )
        return await self._artifacts(query)

    # The Trash (ADR 0014).

    async def mark_deleted(self, artifact_id: ArtifactId, *, by: str) -> None:
        query = (
            update(_ArtifactRow)
            .where(_ArtifactRow.id == artifact_id)
            .values(deleted_at=func.now(), deleted_by=by)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(query)

    async def restore(
        self, meeting_id: MeetingId, artifact_id: ArtifactId, *, trashed_since: datetime
    ) -> Artifact | None:
        """Out of the Trash; None if it isn't there, or has been past its retention."""
        query = (
            update(_ArtifactRow)
            .where(
                _ArtifactRow.meeting_id == meeting_id,
                _ArtifactRow.id == artifact_id,
                _ArtifactRow.deleted_at >= trashed_since,
            )
            .values(deleted_at=None, deleted_by=None)
            .returning(_ArtifactRow.id)
        )
        async with self._session_factory() as session, session.begin():
            restored = (await session.execute(query)).scalar_one_or_none()
        return await self.get(meeting_id, artifact_id) if restored else None

    async def trashed(self, meeting_id: MeetingId, *, since: datetime) -> list[Artifact]:
        """Those in the Trash that can still be restored, most recently deleted first."""
        query = (
            select(_ArtifactRow)
            .where(_ArtifactRow.meeting_id == meeting_id, _ArtifactRow.deleted_at >= since)
            .order_by(_ArtifactRow.deleted_at.desc(), _ArtifactRow.id)
        )
        return await self._artifacts(query)

    async def expired(self, deleted_before: datetime) -> list[Artifact]:
        """Those in the Trash past their retention, to purge."""
        query = select(_ArtifactRow).where(_ArtifactRow.deleted_at < deleted_before)
        return await self._artifacts(query)

    async def every(self, meeting_id: MeetingId) -> list[Artifact]:
        """Every Artifact of the meeting, those in the Trash too."""
        return await self._artifacts(
            select(_ArtifactRow).where(_ArtifactRow.meeting_id == meeting_id)
        )

    async def remove(self, artifact_id: ArtifactId, *, by: str | None = None) -> None:
        deletion = delete(_ArtifactRow).where(_ArtifactRow.id == artifact_id)
        await purge(self._session_factory, "artifact", deletion, by=by)

    async def _found(self, meeting_id: MeetingId, artifact_id: ArtifactId) -> Artifact:
        found = await self.get(meeting_id, artifact_id)
        if found is None:
            raise LookupError(f"Artifact {artifact_id} vanished as it was written")
        return found

    async def writing(self, artifact_id: ArtifactId, number: int) -> None:
        await self._update(artifact_id, number, status=VersionStatus.WRITING.value)

    async def ready(self, artifact_id: ArtifactId, number: int, written: WrittenArtifact) -> None:
        await self._update(
            artifact_id,
            number,
            status=VersionStatus.READY.value,
            title=written.title,
            filename=written.filename,
            unsupported_figures=written.unsupported_figures,
            blocks=[block.model_dump(mode="json") for block in written.blocks],
            passages=[_PASSAGE.dump_python(p, mode="json") for p in written.passages],
            finished_at=func.now(),
        )

    async def failed(self, artifact_id: ArtifactId, number: int, reason: str) -> None:
        await self._update(
            artifact_id,
            number,
            status=VersionStatus.FAILED.value,
            failure=reason,
            finished_at=func.now(),
        )

    async def fail_in_progress(self, reason: str) -> int:
        """Every Version still Queued or Writing becomes Failed; how many there were."""
        query = (
            update(_VersionRow)
            .where(_VersionRow.status.in_([status.value for status in IN_PROGRESS]))
            .values(status=VersionStatus.FAILED.value, failure=reason, finished_at=func.now())
            .returning(_VersionRow.id)
        )
        async with self._session_factory() as session, session.begin():
            return len((await session.execute(query)).all())

    async def _update(self, artifact_id: ArtifactId, number: int, **values: object) -> None:
        query = (
            update(_VersionRow)
            # A lost acknowledgement of Ready must not let failure handling undo it.
            .where(
                _VersionRow.artifact_id == artifact_id,
                _VersionRow.number == number,
                _VersionRow.status.in_(IN_PROGRESS),
            )
            .values(**values)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(query)

    async def _artifacts(self, query: Select[_ArtifactRow]) -> list[Artifact]:
        async with self._session_factory() as session:
            rows = (await session.execute(query)).scalars().all()
            versions = await self._versions(session, [row.id for row in rows])
        return [_artifact(row, versions[row.id]) for row in rows]

    @staticmethod
    async def _versions(
        session: AsyncSession, artifact_ids: Sequence[UUID]
    ) -> dict[UUID, list[Version]]:
        by_artifact: defaultdict[UUID, list[Version]] = defaultdict(list)
        if not artifact_ids:
            return by_artifact
        # Lists need only which Materials each Version cites, not its blocks and passages.
        query = (
            select(
                _VersionRow,
                _jsonb_all(_VersionRow.blocks, "$[*].sources[*]"),
                _jsonb_all(_VersionRow.passages, "$[*].material_id"),
            )
            .options(defer(_VersionRow.blocks), defer(_VersionRow.passages))
            .where(_VersionRow.artifact_id.in_(artifact_ids))
            .order_by(_VersionRow.artifact_id, _VersionRow.number)
        )
        for row, sources, materials in (await session.execute(query)).all():
            by_artifact[row.artifact_id].append(row.to_version(sources or [], materials or []))
        return by_artifact


def _artifact(row: _ArtifactRow, versions: list[Version]) -> Artifact:
    return Artifact(
        id=row.id,
        meeting_id=row.meeting_id,
        requested_by=row.requested_by,
        request=ArtifactRequest(
            kind=ArtifactKind(row.kind),
            request=row.request,
            length=Length(row.length),
            sources=frozenset(Source(source) for source in row.sources),
            columns=tuple(_COLUMN.validate_python(stored) for stored in row.columns),
            outline=_outline(row),
            theme=_theme(row),
        ),
        created_at=row.created_at,
        versions=tuple(versions),
        deleted_at=row.deleted_at,
        deleted_by=row.deleted_by,
    )


def _outline(row: _ArtifactRow) -> Outline | None:
    if row.outline_filename is None or row.outline_text is None:
        return None
    return Outline(filename=row.outline_filename, text=row.outline_text)


def _stored_theme(theme: DeckTheme | None) -> dict[str, Any]:
    match theme:
        case PresetTheme(key=key):
            return {"theme_preset": key}
        case UploadedTheme(id=theme_id, name=name):
            return {"theme_id": theme_id, "theme_name": name}
        case None:
            return {}


def _theme(row: _ArtifactRow) -> DeckTheme | None:
    """A Deck's Theme: one requested before Themes were, or whose upload is gone, the default."""
    if row.kind != ArtifactKind.DECK.value:
        return None
    if row.theme_id is not None and row.theme_name is not None:
        return UploadedTheme(id=row.theme_id, name=row.theme_name)
    return PresetTheme(key=row.theme_preset or DEFAULT_THEME)


def _jsonb_all(
    column: InstrumentedAttribute[list[dict[str, object]] | None]
    | InstrumentedAttribute[list[dict[str, str]] | None],
    path: str,
) -> Function[Any]:
    """Every value at `path` in the column's JSON; None where the column is."""
    return func.jsonb_path_query_array(column, cast(path, JSONPATH), type_=JSONB)
