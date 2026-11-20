import uuid
from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from cocall.db import Base, SessionFactory
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.transcript.model import MeetingId


class _MeetingRow(Base):
    __tablename__ = "meetings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    platform: Mapped[str] = mapped_column(String(32))
    url: Mapped[str]
    recall_bot_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def to_meeting(self) -> Meeting:
        return Meeting(
            id=self.id,
            platform=Platform(self.platform),
            url=self.url,
            recall_bot_id=self.recall_bot_id,
            status=MeetingStatus(self.status),
            started_at=self.started_at,
            ended_at=self.ended_at,
        )


class MeetingRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def create(self, *, platform: Platform, url: str) -> Meeting:
        row = _MeetingRow(
            id=uuid.uuid4(), platform=platform.value, url=url, status=MeetingStatus.CREATED.value
        )
        async with self._session_factory() as session, session.begin():
            session.add(row)
        return row.to_meeting()

    async def get(self, meeting_id: MeetingId) -> Meeting | None:
        async with self._session_factory() as session:
            row = await session.get(_MeetingRow, meeting_id)
        return row.to_meeting() if row else None
