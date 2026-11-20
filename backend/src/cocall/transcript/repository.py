import uuid
from dataclasses import replace
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, String, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from cocall.db import Base, SessionFactory
from cocall.transcript.model import (
    MeetingId,
    Participant,
    Transcript,
    Utterance,
    UtteranceId,
)

# meeting_id foreign keys exist in the migrations; the ORM omits them so that
# transcript does not depend on meetings (see docs/agents/architecture.md).


_FOREIGN_KEY_VIOLATION = "23503"


class UnknownMeetingError(LookupError):
    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"No meeting with id {meeting_id}")
        self.meeting_id = meeting_id


class _ParticipantRow(Base):
    __tablename__ = "participants"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    meeting_id: Mapped[uuid.UUID]
    key: Mapped[str]
    name: Mapped[str]


class _UtteranceRow(Base):
    __tablename__ = "utterances"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    meeting_id: Mapped[uuid.UUID]
    participant_id: Mapped[int] = mapped_column(BigInteger)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    text: Mapped[str]
    language: Mapped[str | None] = mapped_column(String(16))


class TranscriptRepository:
    """Stores Utterances as spoken (ADR 0004) and reads back a meeting's Transcript."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def accept(self, utterance: Utterance) -> None:
        await self.store(utterance)

    async def store(self, utterance: Utterance) -> Utterance:
        """Store the Utterance and return it with the id it will be read back with."""
        try:
            utterance_id = await self._insert(utterance)
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) != _FOREIGN_KEY_VIOLATION:
                raise
            raise UnknownMeetingError(utterance.meeting_id) from error
        return replace(utterance, id=utterance_id)

    async def _insert(self, utterance: Utterance) -> UtteranceId:
        async with self._session_factory() as session, session.begin():
            participant_id = await _upsert_participant(
                session, utterance.meeting_id, utterance.participant
            )
            row = _UtteranceRow(
                meeting_id=utterance.meeting_id,
                participant_id=participant_id,
                started_at=utterance.started_at,
                ended_at=utterance.ended_at,
                text=utterance.text,
                language=utterance.language,
            )
            session.add(row)
            await session.flush()
            return row.id

    async def transcript(self, meeting_id: MeetingId) -> Transcript:
        query = (
            select(_UtteranceRow, _ParticipantRow)
            .join(_ParticipantRow, _ParticipantRow.id == _UtteranceRow.participant_id)
            .where(_UtteranceRow.meeting_id == meeting_id)
            .order_by(_UtteranceRow.started_at, _UtteranceRow.id)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(query)).all()
        utterances = tuple(_to_utterance(utterance, participant) for utterance, participant in rows)
        return Transcript(meeting_id=meeting_id, utterances=utterances)


async def _upsert_participant(
    session: AsyncSession, meeting_id: MeetingId, participant: Participant
) -> int:
    statement = (
        insert(_ParticipantRow)
        .values(meeting_id=meeting_id, key=participant.key, name=participant.name)
        .on_conflict_do_update(
            index_elements=[_ParticipantRow.meeting_id, _ParticipantRow.key],
            set_={"name": participant.name},
        )
        .returning(_ParticipantRow.id)
    )
    return (await session.execute(statement)).scalar_one()


def _to_utterance(row: _UtteranceRow, participant: _ParticipantRow) -> Utterance:
    return Utterance(
        meeting_id=row.meeting_id,
        participant=Participant(key=participant.key, name=participant.name),
        started_at=row.started_at,
        ended_at=row.ended_at,
        text=row.text,
        language=row.language,
        id=row.id,
    )
