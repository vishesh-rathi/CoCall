import uuid
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, Select, String, delete, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.audit import purge
from app.core.db import Base, SessionFactory, writing_for_meeting
from app.core.locks import KeyedLocks
from app.materials.model import IndexState, Material, MaterialId, Sharing
from app.transcript.model import MeetingId

# meeting_id's foreign key to meetings exists in the migrations; the ORM leaves it out so that
# materials does not depend on meetings.


class MaterialNotFoundError(LookupError):
    def __init__(self, material_id: MaterialId) -> None:
        super().__init__(f"No material {material_id} in this meeting")


class _MaterialRow(Base):
    __tablename__ = "materials"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    meeting_id: Mapped[uuid.UUID]
    filename: Mapped[str] = mapped_column(String(255))
    sharing: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    failure: Mapped[str | None]
    searchable: Mapped[bool] = mapped_column(default=False)
    locations: Mapped[list[str]] = mapped_column(ARRAY(String))
    keyterms: Mapped[list[str]] = mapped_column(ARRAY(String(64)))
    screened: Mapped[bool] = mapped_column(default=False)
    flagged: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    flagged_passages: Mapped[dict[str, list[str]]] = mapped_column(JSONB, default=dict)
    """By document number (JSON keys are strings), the sentences flagged in it."""
    uploaded_by: Mapped[str] = mapped_column(String(320))
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    withdrawal_owed: Mapped[bool] = mapped_column(default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(String(320))

    def to_material(self) -> Material:
        return Material(
            id=self.id,
            meeting_id=self.meeting_id,
            filename=self.filename,
            sharing=Sharing(self.sharing),
            state=IndexState(self.state),
            locations=tuple(self.locations),
            keyterms=tuple(self.keyterms),
            uploaded_by=self.uploaded_by,
            uploaded_at=self.uploaded_at,
            searchable=self.searchable,
            failure=self.failure,
            screened=self.screened,
            flagged=frozenset(self.flagged),
            passages={int(n): tuple(found) for n, found in self.flagged_passages.items()},
            withdrawal_owed=self.withdrawal_owed,
            deleted_at=self.deleted_at,
            deleted_by=self.deleted_by,
        )


# A purge must finish removing existing copies before a late answer can save another.
citation_writes = KeyedLocks[MeetingId]()


@asynccontextmanager
async def writing_with_citations(
    sessions: SessionFactory, meeting_id: MeetingId, cited: set[MaterialId]
) -> AsyncGenerator[tuple[AsyncSession, set[MaterialId]]]:
    """A meeting write and the cited Materials removed since retrieval. Only writes
    carrying a passage need to wait for purge listeners."""
    guard = citation_writes.for_key(meeting_id) if cited else nullcontext()
    async with guard, writing_for_meeting(sessions, meeting_id) as session:
        missing: set[MaterialId] = set()
        if cited:
            query = select(_MaterialRow.id).where(
                _MaterialRow.meeting_id == meeting_id,
                _MaterialRow.id.in_(cited),
                _MaterialRow.deleted_at.is_(None),
            )
            missing = cited.difference(await session.scalars(query))
        yield session, missing


class MaterialRepository:
    """Every read but `get(..., include_deleted=True)`, `trashed` and `expired` leaves out
    Materials in the Trash (ADR 0014)."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add(
        self,
        *,
        id: MaterialId | None = None,
        meeting_id: MeetingId,
        filename: str,
        locations: list[str],
        keyterms: tuple[str, ...],
        uploaded_by: str,
        screened: bool = False,
    ) -> Material:
        """Stored Internal and Indexing: every upload is, until someone marks it Shareable."""
        row = _MaterialRow(
            id=id or uuid.uuid4(),
            meeting_id=meeting_id,
            filename=filename,
            sharing=Sharing.INTERNAL.value,
            state=IndexState.INDEXING.value,
            searchable=False,
            locations=locations,
            keyterms=list(keyterms),
            uploaded_by=uploaded_by,
            screened=screened,
            flagged=[],
            flagged_passages={},
        )
        async with writing_for_meeting(self._session_factory, meeting_id) as session:
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row.to_material()

    async def get(
        self, meeting_id: MeetingId, material_id: MaterialId, *, include_deleted: bool = False
    ) -> Material:
        query = select(_MaterialRow).where(
            _MaterialRow.id == material_id, _MaterialRow.meeting_id == meeting_id
        )
        if not include_deleted:
            query = query.where(_MaterialRow.deleted_at.is_(None))
        return await self._one(query, material_id)

    async def of_meeting(self, meeting_id: MeetingId) -> list[Material]:
        """The meeting's Materials in upload order."""
        return await self._all(_in_order(_present().where(_MaterialRow.meeting_id == meeting_id)))

    async def trashed(self, meeting_id: MeetingId, *, since: datetime) -> list[Material]:
        """In the Trash since `since` or later: anything older waits only for its purge."""
        query = select(_MaterialRow).where(
            _MaterialRow.meeting_id == meeting_id, _MaterialRow.deleted_at >= since
        )
        return await self._all(query.order_by(_MaterialRow.deleted_at.desc()))

    async def deleted_ids(self, meeting_id: MeetingId) -> set[MaterialId]:
        """Every deleted Material of the meeting, however long ago: one past its retention
        waits for its purge but is no less deleted."""
        query = select(_MaterialRow.id).where(
            _MaterialRow.meeting_id == meeting_id, _MaterialRow.deleted_at.is_not(None)
        )
        async with self._session_factory() as session:
            return set((await session.execute(query)).scalars())

    async def every(self, meeting_id: MeetingId) -> list[Material]:
        """In the Trash or not: what a purge of the meeting must erase."""
        return await self._all(select(_MaterialRow).where(_MaterialRow.meeting_id == meeting_id))

    async def indexing(self) -> list[Material]:
        """Every meeting's Materials still going into the Knowledge Base."""
        return await self._all(_present().where(_MaterialRow.state == IndexState.INDEXING.value))

    async def unscreened(self) -> list[Material]:
        """Every meeting's Materials, in the Trash or not, not yet screened, oldest first: one
        restored from the Trash needs no screening of its own."""
        return await self._all(
            _in_order(select(_MaterialRow).where(_MaterialRow.screened.is_(False)))
        )

    async def record_screen(
        self,
        material_id: MaterialId,
        flagged: frozenset[int],
        passages: Mapping[int, tuple[str, ...]],
    ) -> None:
        """Its screen's outcome; nothing if it was purged meanwhile."""
        statement = (
            update(_MaterialRow)
            .where(_MaterialRow.id == material_id)
            .values(
                screened=True,
                flagged=sorted(flagged),
                flagged_passages={str(n): list(found) for n, found in sorted(passages.items())},
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)

    async def expired(self, deleted_before: datetime) -> list[Material]:
        return await self._all(select(_MaterialRow).where(_MaterialRow.deleted_at < deleted_before))

    async def has_any(self, meeting_id: MeetingId) -> bool:
        query = _present().where(_MaterialRow.meeting_id == meeting_id).limit(1)
        async with self._session_factory() as session:
            return (await session.execute(query)).first() is not None

    async def keyterms(self, meeting_id: MeetingId) -> list[tuple[str, ...]]:
        """Each Material's keyterms, in upload order."""
        query = _in_order(
            select(_MaterialRow.keyterms).where(
                _MaterialRow.meeting_id == meeting_id, _MaterialRow.deleted_at.is_(None)
            )
        )
        async with self._session_factory() as session:
            return [tuple(terms) for terms in (await session.execute(query)).scalars().all()]

    async def finish_indexing(
        self, material: Material, state: IndexState, failure: str | None = None
    ) -> bool:
        """Record how its indexing ended, unless its sharing changed meanwhile, which started
        indexing afresh. Whether it was recorded."""
        values: dict[str, Any] = {"state": state.value, "failure": failure}
        if state is IndexState.READY:
            values["searchable"] = True
        statement = (
            update(_MaterialRow)
            .where(
                _MaterialRow.id == material.id,
                _MaterialRow.state == IndexState.INDEXING.value,
                _MaterialRow.sharing == material.sharing.value,
            )
            .values(**values)
            .returning(_MaterialRow.id)
        )
        async with self._session_factory() as session, session.begin():
            return (await session.execute(statement)).scalar_one_or_none() is not None

    async def set_sharing(
        self, meeting_id: MeetingId, material_id: MaterialId, sharing: Sharing, *, afresh: bool
    ) -> Material:
        """With `afresh`, Indexing again: the Knowledge Base hasn't confirmed the new sharing
        yet."""
        restart = _INDEXING_AFRESH if afresh else {}
        return await self._update(meeting_id, material_id, sharing=sharing.value, **restart)

    async def reindexing(self, meeting_id: MeetingId, material_id: MaterialId) -> Material:
        return await self._update(meeting_id, material_id, **_INDEXING_AFRESH)

    async def failed(self, material: Material, failure: str) -> Material:
        return await self._update(
            material.meeting_id, material.id, state=IndexState.FAILED.value, failure=failure
        )

    async def mark_deleted(self, material: Material, *, by: str) -> Material:
        """Its documents are then owed a withdrawal from the Knowledge Base."""
        return await self._update(
            material.meeting_id,
            material.id,
            deleted_at=func.now(),
            deleted_by=by,
            withdrawal_owed=True,
        )

    async def owe_withdrawal(self, meeting_id: MeetingId) -> list[Material]:
        """Every Material of a meeting just deleted, now owed a withdrawal."""
        statement = (
            update(_MaterialRow)
            .where(_MaterialRow.meeting_id == meeting_id, _MaterialRow.deleted_at.is_(None))
            .values(withdrawal_owed=True)
            .returning(_MaterialRow)
        )
        async with self._session_factory() as session, session.begin():
            return [row.to_material() for row in (await session.execute(statement)).scalars()]

    async def owing_withdrawal(self) -> list[Material]:
        return await self._all(select(_MaterialRow).where(_MaterialRow.withdrawal_owed))

    async def still_owes_withdrawal(self, material_id: MaterialId) -> bool:
        query = select(_MaterialRow.withdrawal_owed).where(_MaterialRow.id == material_id)
        async with self._session_factory() as session:
            return bool((await session.execute(query)).scalar_one_or_none())

    async def withdrawn(self, material_id: MaterialId) -> None:
        statement = (
            update(_MaterialRow).where(_MaterialRow.id == material_id).values(withdrawal_owed=False)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)

    async def restore(
        self, meeting_id: MeetingId, material_id: MaterialId, *, trashed_since: datetime
    ) -> Material:
        """Out of the Trash and Indexing, as it is ingested again; MaterialNotFoundError if it
        went in before `trashed_since`, checked in the same statement as the restore."""
        statement = (
            update(_MaterialRow)
            .where(
                _MaterialRow.id == material_id,
                _MaterialRow.meeting_id == meeting_id,
                _MaterialRow.deleted_at >= trashed_since,
            )
            .values(deleted_at=None, deleted_by=None, **_INDEXING_AFRESH)
            .returning(_MaterialRow)
        )
        return await self._one(statement, material_id)

    async def remove(self, material_id: MaterialId, *, by: str | None = None) -> None:
        deletion = delete(_MaterialRow).where(_MaterialRow.id == material_id)
        await purge(self._session_factory, "material", deletion, by=by)

    async def _update(
        self, meeting_id: MeetingId, material_id: MaterialId, **values: Any
    ) -> Material:
        statement = (
            update(_MaterialRow)
            .where(
                _MaterialRow.id == material_id,
                _MaterialRow.meeting_id == meeting_id,
                _MaterialRow.deleted_at.is_(None),
            )
            .values(**values)
            .returning(_MaterialRow)
        )
        return await self._one(statement, material_id)

    async def _one(self, statement: Any, material_id: MaterialId) -> Material:
        async with self._session_factory() as session, session.begin():
            row = (await session.execute(statement)).scalar_one_or_none()
        if row is None:
            raise MaterialNotFoundError(material_id)
        return row.to_material()

    async def _all(self, query: Select[_MaterialRow]) -> list[Material]:
        async with self._session_factory() as session:
            return [row.to_material() for row in (await session.execute(query)).scalars().all()]


_INDEXING_AFRESH: dict[str, Any] = {
    "state": IndexState.INDEXING.value,
    "failure": None,
    "withdrawal_owed": False,
}


def _present() -> Select[_MaterialRow]:
    return select(_MaterialRow).where(_MaterialRow.deleted_at.is_(None))


def _in_order[T](query: Select[T]) -> Select[T]:
    return query.order_by(_MaterialRow.uploaded_at, _MaterialRow.id)
