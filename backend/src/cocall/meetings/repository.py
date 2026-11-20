import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cocall.accounts import User, UserId, normalize_email
from cocall.db import Base, SessionFactory
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.transcript.model import MeetingId

# owner_id's foreign key to users exists in the migrations; the ORM leaves it out so that
# meetings needs only accounts' model and email rule, not its tables.


class _DelegateRow(Base):
    __tablename__ = "meeting_delegates"

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    email: Mapped[str] = mapped_column(String(320), primary_key=True)


class _MeetingRow(Base):
    __tablename__ = "meetings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID]
    platform: Mapped[str] = mapped_column(String(32))
    url: Mapped[str]
    ingest_token: Mapped[str] = mapped_column(String(64), unique=True)
    recall_bot_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delegates: Mapped[list[_DelegateRow]] = relationship(lazy="selectin", passive_deletes=True)

    def to_meeting(self) -> Meeting:
        return Meeting(
            id=self.id,
            owner_id=self.owner_id,
            platform=Platform(self.platform),
            url=self.url,
            recall_bot_id=self.recall_bot_id,
            status=MeetingStatus(self.status),
            created_at=self.created_at,
            started_at=self.started_at,
            ended_at=self.ended_at,
            delegate_emails=frozenset(delegate.email for delegate in self.delegates),
        )


class MeetingRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self, *, owner_id: UserId, platform: Platform, url: str, ingest_token: str
    ) -> Meeting:
        row = _MeetingRow(
            id=uuid.uuid4(),
            owner_id=owner_id,
            platform=platform.value,
            url=url,
            ingest_token=ingest_token,
            status=MeetingStatus.CREATED.value,
        )
        async with self._session_factory() as session, session.begin():
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row.to_meeting()

    async def get(self, meeting_id: MeetingId) -> Meeting | None:
        async with self._session_factory() as session:
            row = await session.get(_MeetingRow, meeting_id)
        return row.to_meeting() if row else None

    async def by_ingest_token(self, ingest_token: str) -> Meeting | None:
        query = select(_MeetingRow).where(_MeetingRow.ingest_token == ingest_token)
        async with self._session_factory() as session:
            row = (await session.execute(query)).scalar_one_or_none()
        return row.to_meeting() if row else None

    async def involving(self, user: User) -> list[Meeting]:
        """Meetings the user owns or is a Delegate of, newest first; the access policy decides."""
        is_delegate = exists().where(
            _DelegateRow.meeting_id == _MeetingRow.id,
            _DelegateRow.email == normalize_email(user.email),
        )
        query = (
            select(_MeetingRow)
            .where((_MeetingRow.owner_id == user.id) | is_delegate)
            .order_by(_MeetingRow.created_at.desc(), _MeetingRow.id)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(query)).scalars().all()
        return [row.to_meeting() for row in rows]

    async def agent_sent(self, meeting_id: MeetingId, recall_bot_id: str) -> Meeting:
        return await self._update(
            meeting_id, recall_bot_id=recall_bot_id, status=MeetingStatus.JOINING.value
        )

    async def set_status(self, meeting_id: MeetingId, status: MeetingStatus) -> Meeting:
        return await self._update(meeting_id, status=status.value)

    async def call_started(self, meeting_id: MeetingId, at: datetime) -> Meeting:
        return await self._update(
            meeting_id,
            status=MeetingStatus.IN_CALL.value,
            started_at=func.coalesce(_MeetingRow.started_at, at),
            ended_at=None,
        )

    async def call_ended(self, meeting_id: MeetingId, at: datetime) -> None:
        """Mark the meeting ended; a no-op if it has been deleted meanwhile."""
        statement = (
            update(_MeetingRow)
            .where(_MeetingRow.id == meeting_id)
            .values(status=MeetingStatus.ENDED.value, ended_at=at)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)

    async def add_delegate(self, meeting_id: MeetingId, email: str) -> Meeting:
        statement = (
            insert(_DelegateRow)
            .values(meeting_id=meeting_id, email=normalize_email(email))
            .on_conflict_do_nothing()
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def remove_delegate(self, meeting_id: MeetingId, email: str) -> Meeting:
        statement = delete(_DelegateRow).where(
            _DelegateRow.meeting_id == meeting_id,
            _DelegateRow.email == normalize_email(email),
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def delete(self, meeting_id: MeetingId) -> None:
        """Remove the meeting; its Delegates and Transcript go with it by foreign-key cascade."""
        async with self._session_factory() as session, session.begin():
            await session.execute(delete(_MeetingRow).where(_MeetingRow.id == meeting_id))

    async def _update(self, meeting_id: MeetingId, **values: Any) -> Meeting:
        statement = update(_MeetingRow).where(_MeetingRow.id == meeting_id).values(**values)
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)


async def _reload(session: AsyncSession, meeting_id: MeetingId) -> Meeting:
    row = await session.get(_MeetingRow, meeting_id, populate_existing=True)
    if row is None:
        raise NoResultFound(f"No meeting {meeting_id}")
    return row.to_meeting()
