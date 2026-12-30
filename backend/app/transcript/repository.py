import uuid
from dataclasses import replace
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Identity, Select, String, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, SessionFactory, writing_for_meeting
from app.transcript.model import (
    MeetingId,
    Participant,
    Transcript,
    Utterance,
    UtteranceId,
)

# meeting_id foreign keys exist in the migrations; the ORM omits them so that
# transcript does not depend on meetings (see docs/agents/architecture.md).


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
    code_mixed_text: Mapped[str | None]
    by_agent: Mapped[bool] = mapped_column(Boolean)


class TranscriptRepository:
    """Stores Utterances as spoken (ADR 0004) and reads back a meeting's Transcript."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def store(self, utterance: Utterance) -> Utterance:
        """Store the Utterance and return it with the id it will be read back with.

        Raises MeetingGoneError if the meeting was deleted meanwhile.
        """
        async with writing_for_meeting(self._session_factory, utterance.meeting_id) as session:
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
                code_mixed_text=utterance.code_mixed_text,
                by_agent=utterance.by_agent,
            )
            session.add(row)
            await session.flush()
            return replace(utterance, id=row.id)

    async def preceding(self, utterance: Utterance, count: int) -> list[Utterance]:
        """Up to `count` Utterances of its meeting stored before `utterance`, oldest first."""
        if utterance.id is None:
            raise ValueError("Only a stored Utterance has a place in the Transcript")
        query = (
            _spoken_in(utterance.meeting_id)
            .where(_UtteranceRow.id < utterance.id)
            .order_by(_UtteranceRow.id.desc())
            .limit(count)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(query)).all()
        return [_to_utterance(row, participant) for row, participant in reversed(rows)]

    async def participant_names(self, meeting_id: MeetingId) -> list[str]:
        query = select(_ParticipantRow.name).where(_ParticipantRow.meeting_id == meeting_id)
        async with self._session_factory() as session:
            return list((await session.execute(query)).scalars().all())

    async def speaker_of(self, utterance_id: UtteranceId) -> str:
        query = (
            select(_ParticipantRow.name)
            .join(_UtteranceRow, _UtteranceRow.participant_id == _ParticipantRow.id)
            .where(_UtteranceRow.id == utterance_id)
        )
        async with self._session_factory() as session:
            return (await session.execute(query)).scalar_one()

    async def transcript(self, meeting_id: MeetingId) -> Transcript:
        query = _spoken_in(meeting_id).order_by(_UtteranceRow.started_at, _UtteranceRow.id)
        async with self._session_factory() as session:
            rows = (await session.execute(query)).all()
        utterances = tuple(_to_utterance(utterance, participant) for utterance, participant in rows)
        return Transcript(meeting_id=meeting_id, utterances=utterances)


def _spoken_in(meeting_id: MeetingId) -> Select[_UtteranceRow, _ParticipantRow]:
    return (
        select(_UtteranceRow, _ParticipantRow)
        .join(_ParticipantRow, _ParticipantRow.id == _UtteranceRow.participant_id)
        .where(_UtteranceRow.meeting_id == meeting_id)
    )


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
        code_mixed_text=row.code_mixed_text,
        by_agent=row.by_agent,
        id=row.id,
    )
