"""The Trash's retention, and the content-free record each purge leaves behind (ADR 0014)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import BigInteger, DateTime, Delete, Identity, String, Uuid, column, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, SessionFactory

TRASH_RETENTION = timedelta(days=7)
PURGE_INTERVAL_S = 3600.0


def retained_since() -> datetime:
    """Anything put in the Trash before this is past its retention."""
    return datetime.now(UTC) - TRASH_RETENTION


type Purged = Literal["meeting", "material", "artifact"]


class _PurgeRow(Base):
    __tablename__ = "purges"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    item_id: Mapped[uuid.UUID]
    deleted_by: Mapped[str | None] = mapped_column(String(320))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


async def purge(
    sessions: SessionFactory, kind: Purged, deletion: Delete, *, by: str | None
) -> None:
    """Remove one row and record its deletion together. A concurrent retry that finds
    nothing leaves no duplicate audit record."""
    statement = deletion.returning(
        column("id", Uuid),
        column("deleted_by", String),
        column("deleted_at", DateTime(timezone=True)),
    )
    async with sessions.begin() as session:
        removed = (await session.execute(statement)).one_or_none()
        if removed is not None:
            session.add(
                _PurgeRow(
                    kind=kind,
                    item_id=removed.id,
                    deleted_by=removed.deleted_by or by,
                    deleted_at=removed.deleted_at or datetime.now(UTC),
                )
            )
