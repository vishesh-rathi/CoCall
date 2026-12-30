import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    DateTime,
    ForeignKey,
    Select,
    String,
    bindparam,
    case,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.accounts import User, UserId, normalize_email
from app.core.audit import purge
from app.core.db import Base, SessionFactory, writing_for_meeting
from app.core.lifetimes import Mute
from app.meetings.model import Meeting, MeetingPhase, MeetingStatus, Platform
from app.transcript.model import MeetingId

_ACTIVE = (MeetingStatus.JOINING.value, MeetingStatus.IN_CALL.value)
_UNFINISHED = (MeetingStatus.CREATED.value, *_ACTIVE)
# Written into the SQL, not bound: a generic plan can't tell that a bound value fits the partial
# indexes' conditions.
_ACTIVE_IN_SQL = bindparam("active", _ACTIVE, expanding=True, literal_execute=True, type_=String())
_UNFINISHED_IN_SQL = bindparam(
    "unfinished", _UNFINISHED, expanding=True, literal_execute=True, type_=String()
)
DELETED_WHILE_JOINING = "The meeting was deleted before CoCall got into the call."

# owner_id's foreign key to users exists in the migrations; the ORM leaves it out so that
# meetings needs only accounts' model and email rule, not its tables.


class _DelegateRow(Base):
    __tablename__ = "meeting_delegates"

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    removed: Mapped[bool] = mapped_column(default=False)
    """The Owner took their access away: kept, so joining the call doesn't give it back."""


class _OwnersSideRow(Base):
    __tablename__ = "meeting_owners_side"

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    participant_key: Mapped[str] = mapped_column(String(128), primary_key=True)


class _AgentToRecallRow(Base):
    """No foreign key to meetings: an Agent must still be recalled once its meeting is purged."""

    __tablename__ = "agents_to_recall"

    meeting_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    bot_id: Mapped[str | None]
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@dataclass(frozen=True, slots=True)
class AgentToRecall:
    """An Agent that must not stay in its call, or get into it, until the bridge says it's out."""

    meeting_id: MeetingId
    bot_id: str | None
    """None if sending it failed without saying whether it went."""
    since: datetime


class _MeetingRow(Base):
    __tablename__ = "meetings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID]
    platform: Mapped[str] = mapped_column(String(32))
    url: Mapped[str]
    call_key: Mapped[str | None]
    """`links.CallLink.call_key`; with the Owner, unique among meetings not over or deleted."""
    ingest_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    """sha256 of the ingest token, so reading the database isn't enough to stream into a
    meeting (security review F11)."""
    voice_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    """sha256 of the token addressing the meeting's voice page; set exactly when voice is on."""
    bot_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(32))
    failure_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    web_checks: Mapped[bool] = mapped_column(default=True)
    client_name: Mapped[str | None] = mapped_column(String(200))
    voice_muted: Mapped[bool] = mapped_column(default=False)
    chat_muted: Mapped[bool] = mapped_column(default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(String(320))
    delegates: Mapped[list[_DelegateRow]] = relationship(lazy="selectin", passive_deletes=True)
    owners_side: Mapped[list[_OwnersSideRow]] = relationship(lazy="selectin", passive_deletes=True)

    def to_meeting(self) -> Meeting:
        return Meeting(
            id=self.id,
            owner_id=self.owner_id,
            platform=Platform(self.platform),
            url=self.url,
            bot_id=self.bot_id,
            status=MeetingStatus(self.status),
            created_at=self.created_at,
            started_at=self.started_at,
            ended_at=self.ended_at,
            delegate_emails=frozenset(d.email for d in self.delegates if not d.removed),
            web_checks=self.web_checks,
            voice=self.voice_token_hash is not None,
            client_name=self.client_name,
            voice_muted=self.voice_muted,
            chat_muted=self.chat_muted,
            failure_reason=self.failure_reason,
            deleted_at=self.deleted_at,
            deleted_by=self.deleted_by,
            owners_side=frozenset(row.participant_key for row in self.owners_side),
        )


_AGENT_SENT = (_MeetingRow.status.in_(_ACTIVE_IN_SQL), _MeetingRow.bot_id.is_not(None))
"""Its Agent was sent and hasn't left yet: joining or in call."""


class MeetingRepository:
    """Every read but `get(..., include_deleted=True)`, `trashed` and `expired` leaves out
    meetings in the Trash (ADR 0014)."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        owner_id: UserId,
        platform: Platform,
        url: str,
        ingest_token: str,
        call_key: str | None = None,
        voice_token: str | None = None,
        client_name: str | None = None,
    ) -> Meeting:
        """With `voice_token`, the meeting has voice on."""
        row = _MeetingRow(
            id=uuid.uuid4(),
            owner_id=owner_id,
            platform=platform.value,
            url=url,
            call_key=call_key,
            ingest_token_hash=_digest(ingest_token),
            voice_token_hash=None if voice_token is None else _digest(voice_token),
            client_name=client_name,
            status=MeetingStatus.CREATED.value,
        )
        async with self._session_factory() as session, session.begin():
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row.to_meeting()

    async def get(self, meeting_id: MeetingId, *, include_deleted: bool = False) -> Meeting | None:
        query = select(_MeetingRow).where(_MeetingRow.id == meeting_id)
        return await self._one(query if include_deleted else _present(query))

    async def by_ingest_token(self, ingest_token: str) -> Meeting | None:
        return await self._one(
            _present(
                select(_MeetingRow).where(_MeetingRow.ingest_token_hash == _digest(ingest_token))
            )
        )

    async def by_voice_token(self, voice_token: str) -> Meeting | None:
        return await self._one(
            _present(
                select(_MeetingRow).where(_MeetingRow.voice_token_hash == _digest(voice_token))
            )
        )

    async def trashed(self, owner_id: UserId, *, since: datetime) -> list[Meeting]:
        """In the Trash since `since` or later: anything older waits only for its purge."""
        query = select(_MeetingRow).where(
            _MeetingRow.owner_id == owner_id, _MeetingRow.deleted_at >= since
        )
        return await self._all(query.order_by(_MeetingRow.deleted_at.desc()))

    async def expired(self, deleted_before: datetime) -> list[Meeting]:
        return await self._all(select(_MeetingRow).where(_MeetingRow.deleted_at < deleted_before))

    async def involving(self, user: User) -> list[Meeting]:
        """Meetings the user owns or is a Delegate of, newest first; the access policy decides."""
        # A union, so each half is found by its own index: an OR would read every meeting.
        owned = _present(select(_MeetingRow.id)).where(_MeetingRow.owner_id == user.id)
        delegated = select(_DelegateRow.meeting_id).where(
            _DelegateRow.email == normalize_email(user.email), _DelegateRow.removed.is_(False)
        )
        query = (
            _present(select(_MeetingRow))
            .where(_MeetingRow.id.in_(owned.union(delegated)))
            .order_by(_MeetingRow.created_at.desc(), _MeetingRow.id)
        )
        return await self._all(query)

    async def agent_sent(self, meeting_id: MeetingId, bot_id: str) -> Meeting:
        """Record the Agent; the meeting is Joining unless the call already reported more (the
        ingest connected, or the call ended, before this record)."""
        joining = case(
            (_MeetingRow.status == MeetingStatus.CREATED.value, MeetingStatus.JOINING.value),
            else_=_MeetingRow.status,
        )
        return await self._update(meeting_id, bot_id=bot_id, status=joining)

    async def failed_to_send(self, meeting_id: MeetingId, reason: str) -> Meeting:
        return await self._update(
            meeting_id, status=MeetingStatus.FAILED.value, failure_reason=reason
        )

    async def unfinished_for(self, owner_id: UserId, call_key: str) -> Meeting | None:
        """The Owner's meeting for this call that isn't over: at most one, by its index."""
        return await self._one(
            _present(select(_MeetingRow)).where(
                _MeetingRow.owner_id == owner_id,
                _MeetingRow.call_key == call_key,
                _MeetingRow.status.in_(_UNFINISHED),
            )
        )

    async def unfinished_in(self, call_key: str) -> list[Meeting]:
        """Every Owner's meeting for this call that isn't over, oldest first."""
        return await self._all(
            _present(select(_MeetingRow))
            .where(_MeetingRow.call_key == call_key, _MeetingRow.status.in_(_UNFINISHED))
            .order_by(_MeetingRow.created_at, _MeetingRow.id)
        )

    async def without_agent(self, created_before: datetime) -> list[Meeting]:
        """Meetings not over that no Agent was recorded for in time: the process stopped, or the
        database went away, while it was being sent."""
        return await self._all(
            _present(select(_MeetingRow)).where(
                _MeetingRow.status.in_(_UNFINISHED_IN_SQL),
                _MeetingRow.bot_id.is_(None),
                _MeetingRow.created_at < created_before,
            )
        )

    async def recall_later(self, meeting_id: MeetingId, bot_id: str | None) -> None:
        """Keep the Agent to be recalled until `recalled`, whatever becomes of its meeting."""
        statement = (
            insert(_AgentToRecallRow)
            .values(meeting_id=meeting_id, bot_id=bot_id)
            .on_conflict_do_update(
                index_elements=[_AgentToRecallRow.meeting_id],
                set_={"bot_id": _AgentToRecallRow.bot_id if bot_id is None else bot_id},
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)

    async def to_recall(self) -> list[AgentToRecall]:
        async with self._session_factory() as session:
            rows = (await session.execute(select(_AgentToRecallRow))).scalars().all()
        return [AgentToRecall(row.meeting_id, row.bot_id, row.since) for row in rows]

    async def recalled(self, meeting_id: MeetingId) -> None:
        async with self._session_factory() as session, session.begin():
            await session.execute(
                delete(_AgentToRecallRow).where(_AgentToRecallRow.meeting_id == meeting_id)
            )

    async def active(self) -> list[Meeting]:
        return await self._all(_present(select(_MeetingRow)).where(*_AGENT_SENT))

    async def active_count(self, owner_id: UserId) -> int:
        """How many of the Owner's meetings have their Agent sent and not yet gone."""
        query = _present(select(func.count()).select_from(_MeetingRow)).where(
            _MeetingRow.owner_id == owner_id, *_AGENT_SENT
        )
        async with self._session_factory() as session:
            return (await session.execute(query)).scalar_one()

    async def call_started(self, meeting_id: MeetingId, at: datetime) -> Meeting:
        """Mark the meeting in call, unless it has already ended or failed."""
        statement = (
            update(_MeetingRow)
            .where(
                _MeetingRow.id == meeting_id,
                _MeetingRow.status.in_(_UNFINISHED),
            )
            .values(
                status=MeetingStatus.IN_CALL.value,
                # The earliest report wins: the ingest connecting, or the bridge's own time.
                started_at=func.least(func.coalesce(_MeetingRow.started_at, at), at),
            )
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def agent_left(
        self, meeting_id: MeetingId, at: datetime, reason: str | None = None
    ) -> bool:
        """Ended if the Agent was in the call, failed for `reason` if it never got in; a no-op
        once over. Whether the meeting is over now and wasn't before."""
        was_in = _MeetingRow.status == MeetingStatus.IN_CALL.value
        return await self._update_unfinished(
            meeting_id,
            status=case((was_in, MeetingStatus.ENDED.value), else_=MeetingStatus.FAILED.value),
            failure_reason=case((was_in, None), else_=reason),
            ended_at=at,
        )

    async def agent_failed(
        self, meeting_id: MeetingId, at: datetime, reason: str | None = None
    ) -> bool:
        return await self._update_unfinished(
            meeting_id, status=MeetingStatus.FAILED.value, failure_reason=reason, ended_at=at
        )

    async def add_delegate(self, meeting_id: MeetingId, email: str) -> Meeting:
        statement = (
            insert(_DelegateRow)
            .values(meeting_id=meeting_id, email=normalize_email(email), removed=False)
            .on_conflict_do_update(
                index_elements=[_DelegateRow.meeting_id, _DelegateRow.email],
                set_={"removed": False},
            )
        )
        async with writing_for_meeting(self._session_factory, meeting_id) as session:
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def share_with(self, meeting_id: MeetingId, email: str) -> Meeting | None:
        """The meeting with `email` a Delegate, without the Owner's asking; None if the Owner
        removed them before."""
        email = normalize_email(email)
        statement = (
            insert(_DelegateRow)
            .values(meeting_id=meeting_id, email=email, removed=False)
            .on_conflict_do_nothing()
        )
        async with writing_for_meeting(self._session_factory, meeting_id) as session:
            await session.execute(statement)
            meeting = await _reload(session, meeting_id)
        return meeting if email in meeting.delegate_emails else None

    async def move_delegate(self, session: AsyncSession, old: str, new: str) -> None:
        """Someone's email changed: they stay a Delegate, or removed, under the new one. What an
        Owner has already said of the new address stands."""
        said_of_new = select(_DelegateRow.meeting_id).where(_DelegateRow.email == new)
        await session.execute(
            delete(_DelegateRow).where(
                _DelegateRow.email == old, _DelegateRow.meeting_id.in_(said_of_new)
            )
        )
        await session.execute(
            update(_DelegateRow).where(_DelegateRow.email == old).values(email=new)
        )

    async def remove_delegate(self, meeting_id: MeetingId, email: str) -> Meeting:
        statement = (
            update(_DelegateRow)
            .where(
                _DelegateRow.meeting_id == meeting_id,
                _DelegateRow.email == normalize_email(email),
            )
            .values(removed=True)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def phase_of(self, meeting_id: MeetingId) -> MeetingPhase:
        meeting = await self.get(meeting_id)
        if meeting is None:
            return MeetingPhase.GONE
        return MeetingPhase.OVER if meeting.status.over else MeetingPhase.ACTIVE

    async def name_of(self, meeting_id: MeetingId) -> str:
        """How CoCall names the meeting in what it writes: the client the Owner named, else the
        platform's call ("Google Meet call")."""
        meeting = await self.get(meeting_id, include_deleted=True)
        if meeting is None:
            return "Meeting"
        return meeting.client_name or f"{meeting.platform.label} call"

    async def voice_on(self, meeting_id: MeetingId) -> bool:
        """False for a meeting in the Trash or gone."""
        meeting = await self.get(meeting_id)
        return meeting is not None and meeting.voice

    async def web_checks_on(self, meeting_id: MeetingId) -> bool:
        """False for a meeting in the Trash or gone: nothing of it may be sent anywhere."""
        meeting = await self.get(meeting_id)
        return meeting is not None and meeting.web_checks

    async def set_web_checks(self, meeting_id: MeetingId, on: bool) -> Meeting:
        return await self._update(meeting_id, web_checks=on)

    async def set_client_name(self, meeting_id: MeetingId, name: str | None) -> Meeting:
        return await self._update(meeting_id, client_name=name)

    async def set_mute(self, meeting_id: MeetingId, what: Mute, muted: bool) -> bool:
        """False if the meeting closed since the request was admitted."""
        return await self._update_unfinished(
            meeting_id, _MeetingRow.deleted_at.is_(None), **{f"{what}_muted": muted}
        )

    async def set_on_owners_side(
        self, meeting_id: MeetingId, participant_key: str, on: bool
    ) -> Meeting:
        """Mark or unmark a participant as speaking for the Owner."""
        async with self._session_factory() as session, session.begin():
            if on:
                await session.execute(
                    insert(_OwnersSideRow)
                    .values(meeting_id=meeting_id, participant_key=participant_key)
                    .on_conflict_do_nothing()
                )
            else:
                await session.execute(
                    delete(_OwnersSideRow).where(
                        _OwnersSideRow.meeting_id == meeting_id,
                        _OwnersSideRow.participant_key == participant_key,
                    )
                )
            return await _reload(session, meeting_id)

    async def owners_side(self, meeting_id: MeetingId) -> frozenset[str]:
        """The participant keys marked as the Owner's Side; empty for a meeting in the Trash
        or gone."""
        meeting = await self.get(meeting_id)
        return meeting.owners_side if meeting is not None else frozenset()

    async def private_names(self, meeting_id: MeetingId) -> list[str]:
        """Names beyond the participants' that no web search for the meeting may carry: the
        client's, if the Owner named it. Empty for a meeting in the Trash or gone."""
        meeting = await self.get(meeting_id)
        return [meeting.client_name] if meeting is not None and meeting.client_name else []

    async def mark_deleted(self, meeting_id: MeetingId, *, by: str) -> None:
        # Restoring the record must never reopen a call that deletion ended.
        unfinished = _MeetingRow.status.in_(_UNFINISHED)
        was_in = _MeetingRow.status == MeetingStatus.IN_CALL.value
        await self._update(
            meeting_id,
            deleted_at=func.now(),
            deleted_by=by,
            status=case(
                (was_in, MeetingStatus.ENDED.value),
                (unfinished, MeetingStatus.FAILED.value),
                else_=_MeetingRow.status,
            ),
            failure_reason=case(
                (was_in, None),
                (unfinished, DELETED_WHILE_JOINING),
                else_=_MeetingRow.failure_reason,
            ),
            ended_at=case((unfinished, func.now()), else_=_MeetingRow.ended_at),
        )

    async def restore(self, meeting_id: MeetingId, *, trashed_since: datetime) -> Meeting | None:
        """Out of the Trash, unless it went in before `trashed_since` (then None): checked in the
        same statement, so a purge already under way never meets a meeting restored meanwhile."""
        statement = (
            update(_MeetingRow)
            .where(_MeetingRow.id == meeting_id, _MeetingRow.deleted_at >= trashed_since)
            .values(deleted_at=None, deleted_by=None)
        )
        async with self._session_factory() as session, session.begin():
            if (await session.execute(statement)).rowcount == 0:  # type: ignore[attr-defined]
                return None
            return await _reload(session, meeting_id)

    async def delete(self, meeting_id: MeetingId, *, by: str | None = None) -> None:
        deletion = delete(_MeetingRow).where(_MeetingRow.id == meeting_id)
        await purge(self._session_factory, "meeting", deletion, by=by)

    async def _update(self, meeting_id: MeetingId, **values: Any) -> Meeting:
        statement = update(_MeetingRow).where(_MeetingRow.id == meeting_id).values(**values)
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
            return await _reload(session, meeting_id)

    async def _update_unfinished(
        self, meeting_id: MeetingId, *also: ColumnElement[bool], **values: Any
    ) -> bool:
        """Whether it was updated: a meeting that is over, or fails `also`, is left as it is."""
        statement = (
            update(_MeetingRow)
            .where(_MeetingRow.id == meeting_id, _MeetingRow.status.in_(_UNFINISHED), *also)
            .values(**values)
            .returning(_MeetingRow.id)
        )
        async with self._session_factory() as session, session.begin():
            return await session.scalar(statement) is not None

    async def _one(self, query: Select[_MeetingRow]) -> Meeting | None:
        async with self._session_factory() as session:
            row = (await session.execute(query)).scalar_one_or_none()
        return row.to_meeting() if row else None

    async def _all(self, query: Select[_MeetingRow]) -> list[Meeting]:
        async with self._session_factory() as session:
            return [row.to_meeting() for row in (await session.execute(query)).scalars().all()]


def _present[T](query: Select[T]) -> Select[T]:
    return query.where(_MeetingRow.deleted_at.is_(None))


async def _reload(session: AsyncSession, meeting_id: MeetingId) -> Meeting:
    row = await session.get(_MeetingRow, meeting_id, populate_existing=True)
    if row is None:
        raise NoResultFound(f"No meeting {meeting_id}")
    return row.to_meeting()


def _digest(token: str) -> str:
    """What is stored of a token: 256 random bits need no salt or slow hash."""
    return hashlib.sha256(token.encode()).hexdigest()
