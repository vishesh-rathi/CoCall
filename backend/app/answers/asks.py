"""Asks as a conversation: each person's questions in a meeting, kept with CoCall's answers so
follow-ups ("and for Pro?") make sense and the conversation survives a reload.

A conversation is private to the one who asked; nobody else, Owner included, reads it.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID
from weakref import WeakValueDictionary

import anyio
from sqlalchemy import BigInteger, DateTime, Identity, String, delete, false, func, select
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.answers.engine import Answer, Answers
from app.answers.prompts import Exchange
from app.answers.web import WebSource
from app.core import tracing
from app.core.db import Base, SessionFactory
from app.core.rate_limit import RateLimitedError, RateLimiter
from app.materials import Audience, MaterialId, Passage
from app.materials.repository import MaterialRepository, citation_writes, writing_with_citations
from app.transcript.model import MeetingId

log = logging.getLogger(__name__)

MAX_FOLLOW_UP_TURNS = 8
"""How many earlier turns the model sees to read a follow-up; older ones only stay on screen."""

_MINUTE_S = 60.0
_HOUR_S = 3_600.0


class AskRateLimitedError(RateLimitedError):
    """The person asked too often, in this meeting or across all of theirs."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__("Too many questions", retry_after_s)


# The foreign keys to meetings and users exist in the migrations; the ORM leaves them out so that
# answers depends on neither module.


@dataclass(frozen=True, slots=True)
class AskTurn:
    id: int
    question: str
    answer: str
    found: bool
    asked_at: datetime
    from_transcript: bool | None = None
    """None for answers kept before CoCall reported its sources."""
    materials: tuple[str, ...] | None = None
    citations: tuple[Passage, ...] | None = None
    """None for answers kept before CoCall cited passages."""
    web_sources: tuple[WebSource, ...] | None = None
    """The web pages the answer rests on; None for answers kept before CoCall used the web."""
    drew_on_removed: bool = False
    """The answer drew on a Material since moved to the Trash or purged: still shown to the one
    who asked, but never again to the model as part of a follow-up (ADR 0014)."""


class _AskRow(Base):
    __tablename__ = "asks"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    meeting_id: Mapped[MeetingId]
    user_id: Mapped[UUID]
    question: Mapped[str]
    answer: Mapped[str]
    found: Mapped[bool]
    from_transcript: Mapped[bool | None]
    materials: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    citations: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB)
    web_sources: Mapped[list[dict[str, str | None]] | None] = mapped_column(JSONB)
    drew_on_removed: Mapped[bool] = mapped_column(server_default=false())
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def to_turn(self) -> AskTurn:
        return AskTurn(
            self.id,
            self.question,
            self.answer,
            self.found,
            self.asked_at,
            from_transcript=self.from_transcript,
            materials=None if self.materials is None else tuple(self.materials),
            citations=None if self.citations is None else tuple(map(_passage, self.citations)),
            web_sources=None
            if self.web_sources is None
            else tuple(map(_web_source, self.web_sources)),
            drew_on_removed=self.drew_on_removed,
        )


class AskRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory
        self._materials = MaterialRepository(session_factory)

    async def add(
        self, meeting_id: MeetingId, user_id: UUID, question: str, answer: Answer
    ) -> AskTurn:
        """Raises MeetingGoneError if the meeting was deleted meanwhile."""
        cited = {c.material_id for c in answer.citations}
        async with writing_with_citations(self._session_factory, meeting_id, cited) as (
            session,
            removed,
        ):
            if removed:
                answer = replace(
                    answer,
                    citations=tuple(c for c in answer.citations if c.material_id not in removed),
                )
            row = _AskRow(
                meeting_id=meeting_id,
                user_id=user_id,
                question=question,
                answer=answer.text,
                found=answer.found,
                drew_on_removed=bool(removed),
                from_transcript=answer.from_transcript,
                materials=list(answer.materials),
                citations=[_stored(citation) for citation in answer.citations],
                web_sources=[_stored_web(source) for source in answer.web_sources],
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row.to_turn()

    async def conversation(
        self,
        meeting_id: MeetingId,
        user_id: UUID,
        *,
        last: int | None = None,
    ) -> list[AskTurn]:
        """The person's turns in the meeting, oldest first; only the `last` few if given. No
        citation of a Material in the Trash is shown: it leaves at once, not at its purge."""
        query = (
            select(_AskRow)
            .where(_AskRow.meeting_id == meeting_id, _AskRow.user_id == user_id)
            .order_by(_AskRow.id.desc())
            .limit(last)
        )
        async with citation_writes.for_key(meeting_id):
            trashed = await self._materials.deleted_ids(meeting_id)
            async with self._session_factory() as session:
                rows = (await session.execute(query)).scalars().all()
        return [_without(row.to_turn(), trashed) for row in reversed(rows)]

    async def clear(self, meeting_id: MeetingId, user_id: UUID) -> None:
        query = delete(_AskRow).where(_AskRow.meeting_id == meeting_id, _AskRow.user_id == user_id)
        async with (
            citation_writes.for_key(meeting_id),
            self._session_factory() as session,
            session.begin(),
        ):
            await session.execute(query)

    async def forget_material(self, material_id: MaterialId) -> None:
        """Passages of a Material purged for good leave every kept answer, and those answers are
        marked as drawn on it (ADR 0014)."""
        cited = [{"material_id": str(material_id)}]
        query = select(_AskRow).where(_AskRow.citations.contains(cited))
        async with self._session_factory() as session, session.begin():
            for row in (await session.execute(query)).scalars().all():
                kept = [c for c in row.citations or [] if c["material_id"] != str(material_id)]
                gone = {c["filename"] for c in row.citations or []} - {c["filename"] for c in kept}
                row.citations = kept
                row.drew_on_removed = True
                row.materials = [name for name in row.materials or [] if name not in gone]


class ConversationClearedError(RuntimeError):
    """A different Panel cleared the conversation while this question was pending."""


@dataclass
class _Conversation:
    # Follow-ups wait for the previous answer. Clear only waits for its database write.
    answering: anyio.Lock = field(default_factory=anyio.Lock)
    saving: anyio.Lock = field(default_factory=anyio.Lock)
    generation: int = 0


class Asks:
    """Each person's Ask conversation in a meeting, answered for the Panel."""

    def __init__(
        self,
        answers: Answers,
        repository: AskRepository,
        *,
        per_minute: int,
        per_hour: int,
    ) -> None:
        """Each person may ask `per_minute` questions a minute in a meeting, and `per_hour` an
        hour across all their meetings, so opening more meetings doesn't multiply what one
        person can spend (security review F2)."""
        self._active = WeakValueDictionary[tuple[MeetingId, UUID], _Conversation]()
        self._answers = answers
        self._repository = repository
        self._per_meeting = RateLimiter(per_minute, _MINUTE_S)
        self._per_person = RateLimiter(per_hour, _HOUR_S)

    async def conversation(self, meeting_id: MeetingId, user_id: UUID) -> Sequence[AskTurn]:
        return await self._repository.conversation(meeting_id, user_id)

    async def ask(
        self,
        meeting_id: MeetingId,
        user_id: UUID,
        question: str,
        *,
        asked_by: str,
    ) -> AskTurn:
        """Answer `question` as a follow-up to the person's conversation so far and keep both.
        Earlier answers drawn on a Material in the Trash, or one purged, are left out of what
        the model sees (ADR 0014).

        Raises AskRateLimitedError past the person's rate, ModelError if the model can't answer
        (nothing is kept then), and MeetingGoneError if the meeting was deleted meanwhile.
        """
        self._admit(meeting_id, user_id)
        state = self._active.setdefault((meeting_id, user_id), _Conversation())
        generation = state.generation
        async with state.answering:
            if generation != state.generation:
                raise ConversationClearedError
            answer = await self._answer(meeting_id, user_id, question, asked_by)
            async with state.saving:
                if generation != state.generation:
                    raise ConversationClearedError
                return await self._repository.add(meeting_id, user_id, question, answer)

    async def _answer(
        self, meeting_id: MeetingId, user_id: UUID, question: str, asked_by: str
    ) -> Answer:
        earlier = await self._repository.conversation(meeting_id, user_id, last=MAX_FOLLOW_UP_TURNS)
        with tracing.operation(
            "answer-ask",
            meeting_id=meeting_id,
            user_id=user_id,
            input=question,
            metadata={"follow_up": bool(earlier)},
        ) as traced:
            answer = await self._answers.answer(
                meeting_id,
                question,
                Audience.PANEL,
                asked_by=asked_by,
                history=[
                    Exchange(turn.question, turn.answer)
                    for turn in earlier
                    if not turn.drew_on_removed
                ],
            )
            traced.output(
                {
                    "answer": answer.text,
                    "found": answer.found,
                    "citations": len(answer.citations),
                    "web_sources": len(answer.web_sources),
                }
            )
        return answer

    def _admit(self, meeting_id: MeetingId, user_id: UUID) -> None:
        """Count the question against both limits, or raise AskRateLimitedError and count it
        against neither."""
        wait = max(
            self._per_meeting.retry_after((meeting_id, user_id)),
            self._per_person.retry_after(user_id),
        )
        if wait > 0:
            raise AskRateLimitedError(wait)
        self._per_meeting.try_acquire((meeting_id, user_id))
        self._per_person.try_acquire(user_id)

    async def forget_material(self, material_id: MaterialId) -> None:
        await self._repository.forget_material(material_id)

    async def clear(self, meeting_id: MeetingId, user_id: UUID) -> None:
        """Forget the person's conversation; the next question starts afresh."""
        state = self._active.setdefault((meeting_id, user_id), _Conversation())
        async with state.saving:
            await self._repository.clear(meeting_id, user_id)
            state.generation += 1
        log.info("Cleared an Ask conversation in meeting %s", meeting_id)


def _without(turn: AskTurn, trashed: Collection[MaterialId]) -> AskTurn:
    if not trashed or not turn.citations:
        return turn
    kept = tuple(c for c in turn.citations if c.material_id not in trashed)
    if len(kept) == len(turn.citations):
        return turn
    gone = {c.filename for c in turn.citations} - {c.filename for c in kept}
    materials = turn.materials and tuple(name for name in turn.materials if name not in gone)
    return replace(turn, citations=kept, materials=materials, drew_on_removed=True)


def _stored(passage: Passage) -> dict[str, str]:
    return {
        "material_id": str(passage.material_id),
        "filename": passage.filename,
        "location": passage.location,
        "text": passage.text,
    }


def _passage(stored: dict[str, str]) -> Passage:
    return Passage(
        UUID(stored["material_id"]), stored["filename"], stored["location"], stored["text"]
    )


def _stored_web(source: WebSource) -> dict[str, str | None]:
    """What the Panel shows of a page: not its text, which stays with the web."""
    return {
        "title": source.title,
        "url": source.url,
        "site": source.site,
        "published": source.published,
    }


def _web_source(stored: dict[str, str | None]) -> WebSource:
    return WebSource(
        title=stored.get("title") or "",
        url=stored.get("url") or "",
        site=stored.get("site") or "",
        text="",
        published=stored.get("published"),
    )
