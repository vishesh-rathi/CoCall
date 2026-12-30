import functools
import uuid
from collections.abc import Collection
from dataclasses import asdict, replace
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Identity, String, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, SessionFactory
from app.materials import MaterialId
from app.materials.repository import writing_with_citations
from app.transcript.model import MeetingId
from app.verifier.model import (
    Finding,
    MaterialCitation,
    Outcome,
    Source,
    Verdict,
    VerdictId,
    WebCitation,
    combined,
)

# Foreign keys to meetings and utterances exist in the migrations; the ORM leaves them out so
# that verifier needs only the Transcript's vocabulary, not its tables.


class _VerdictRow(Base):
    __tablename__ = "verdicts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    meeting_id: Mapped[MeetingId]
    utterance_id: Mapped[int] = mapped_column(BigInteger)
    claim: Mapped[str]
    outcome: Mapped[str | None] = mapped_column(String(16))
    correction: Mapped[str | None]
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    web_eligible: Mapped[bool]
    specific: Mapped[bool]
    awaiting_indexing: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def to_verdict(self) -> Verdict:
        return Verdict(
            meeting_id=self.meeting_id,
            utterance_id=self.utterance_id,
            claim=self.claim,
            outcome=None if self.outcome is None else Outcome(self.outcome),
            findings=tuple(_finding(stored) for stored in self.findings),
            web_eligible=self.web_eligible,
            specific=self.specific,
            awaiting_indexing=self.awaiting_indexing,
            id=self.id,
        )


def _values(verdict: Verdict) -> dict[str, Any]:
    return {
        "outcome": None if verdict.outcome is None else verdict.outcome.value,
        "correction": verdict.correction,
        "findings": [_stored(finding) for finding in verdict.findings],
        "web_eligible": verdict.web_eligible,
        "specific": verdict.specific,
        "awaiting_indexing": verdict.awaiting_indexing,
    }


class VerdictRepository:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def store(self, verdict: Verdict) -> Verdict:
        """Store it and return it with its id. Raises MeetingGoneError if the meeting (and so its
        Utterance) was deleted meanwhile."""
        async with writing_with_citations(
            self._session_factory, verdict.meeting_id, _cited(verdict)
        ) as (session, removed):
            verdict = functools.reduce(_without_material, removed, verdict)
            row = _VerdictRow(
                meeting_id=verdict.meeting_id,
                utterance_id=verdict.utterance_id,
                claim=verdict.claim,
                **_values(verdict),
            )
            session.add(row)
            await session.flush()
        return row.to_verdict()

    async def replace(self, verdict: Verdict, *, was: Verdict) -> Verdict | None:
        """A stored Verdict judged again, written only if it is still as it `was` when read; None
        if it changed meanwhile (a Material purged, another pass), so a judgement made from what
        is now stale never overwrites it, or if it newly cites a Material since removed. One it
        already cited may be in the Trash: a restore brings it back."""
        before = _values(was)
        statement = (
            update(_VerdictRow)
            .where(
                _VerdictRow.id == verdict.id,
                _VerdictRow.findings == before["findings"],
                _VerdictRow.outcome.is_not_distinct_from(before["outcome"]),
                _VerdictRow.awaiting_indexing.is_(before["awaiting_indexing"]),
            )
            .values(**_values(verdict))
            .returning(_VerdictRow)
        )
        async with writing_with_citations(
            self._session_factory, verdict.meeting_id, _cited(verdict)
        ) as (session, removed):
            if removed - _cited(was):
                return None
            row = (await session.execute(statement)).scalar_one_or_none()
            return None if row is None else row.to_verdict()

    async def of_meeting(
        self, meeting_id: MeetingId, *outcomes: Outcome, trashed: Collection[MaterialId] = ()
    ) -> list[Verdict]:
        """The meeting's Verdicts with any of `outcomes`, oldest first, judged as if no Material
        in `trashed` existed: a deleted Material leaves the Panel at once, not at its purge."""
        stored = await self._where(
            _VerdictRow.meeting_id == meeting_id,
            _VerdictRow.outcome.in_([outcome.value for outcome in outcomes]),
        )
        shown = [functools.reduce(_without_material, trashed, verdict) for verdict in stored]
        return [verdict for verdict in shown if verdict.outcome in outcomes]

    async def awaiting_judgement(self, meeting_id: MeetingId) -> list[Verdict]:
        """Claims left for the post-call pass."""
        return await self._where(
            _VerdictRow.meeting_id == meeting_id, _VerdictRow.outcome.is_(None)
        )

    async def meetings_awaiting_judgement(self) -> list[MeetingId]:
        """Every meeting with a Claim still left for the post-call pass."""
        query = select(_VerdictRow.meeting_id).where(_VerdictRow.outcome.is_(None)).distinct()
        async with self._session_factory() as session:
            return list((await session.execute(query)).scalars().all())

    async def meetings_awaiting_indexing(self) -> list[MeetingId]:
        """Every meeting with a Claim to judge again once its Materials are indexed."""
        query = (
            select(_VerdictRow.meeting_id).where(_VerdictRow.awaiting_indexing.is_(True)).distinct()
        )
        async with self._session_factory() as session:
            return list((await session.execute(query)).scalars().all())

    async def missing_finding(self, since: datetime) -> list[Verdict]:
        """Verdicts given since `since` without a Finding that couldn't be made yet: the
        Materials', or the web's on a Web-eligible Claim."""
        return await self._where(
            _VerdictRow.outcome.is_not(None),
            _VerdictRow.created_at >= since,
            or_(
                ~_VerdictRow.findings.contains([{"source": Source.MATERIALS.value}]),
                _VerdictRow.web_eligible.is_(True)
                & ~_VerdictRow.findings.contains([{"source": Source.WEB.value}]),
            ),
        )

    async def get(self, verdict_id: VerdictId) -> Verdict | None:
        """The Verdict as stored now; None once its meeting is deleted."""
        async with self._session_factory() as session:
            row = await session.get(_VerdictRow, verdict_id)
            return None if row is None else row.to_verdict()

    async def forget_material(self, material_id: MaterialId) -> list[Verdict]:
        """Every Finding citing the Material, purged for good, made as if it never existed: its
        passage, quote and correction are gone and each Verdict is combined again (ADR 0014).
        Returns the Verdicts changed."""
        cited = [{"citation": {"material_id": str(material_id)}}]
        query = select(_VerdictRow).where(_VerdictRow.findings.contains(cited))
        changed: list[Verdict] = []
        async with self._session_factory() as session, session.begin():
            for row in (await session.execute(query)).scalars().all():
                verdict = _without_material(row.to_verdict(), material_id)
                for key, value in _values(verdict).items():
                    setattr(row, key, value)
                changed.append(replace(verdict, id=row.id))
        return changed

    async def awaiting_indexing(self, meeting_id: MeetingId) -> list[Verdict]:
        return await self._where(
            _VerdictRow.meeting_id == meeting_id, _VerdictRow.awaiting_indexing.is_(True)
        )

    async def _where(self, *conditions: Any) -> list[Verdict]:
        query = select(_VerdictRow).where(*conditions).order_by(_VerdictRow.id)
        async with self._session_factory() as session:
            return [row.to_verdict() for row in (await session.execute(query)).scalars().all()]


def _stored(finding: Finding) -> dict[str, Any]:
    citation = None if finding.citation is None else asdict(finding.citation)
    if citation is not None and isinstance(finding.citation, MaterialCitation):
        citation["material_id"] = citation["material_id"] and str(citation["material_id"])
    return {
        "source": finding.source.value,
        "outcome": finding.outcome.value,
        "citation": citation,
        "correction": finding.correction,
    }


def _finding(stored: dict[str, Any]) -> Finding:
    source = Source(stored["source"])
    citation: MaterialCitation | WebCitation | None = None
    if (cited := stored.get("citation")) is not None:
        if source is Source.WEB:
            citation = WebCitation(**cited)
        else:
            material_id = cited.get("material_id")
            citation = MaterialCitation(
                **(cited | {"material_id": material_id and uuid.UUID(material_id)})
            )
    return Finding(source, Outcome(stored["outcome"]), citation, stored.get("correction"))


def _cited(verdict: Verdict) -> set[MaterialId]:
    return {
        f.citation.material_id
        for f in verdict.findings
        if isinstance(f.citation, MaterialCitation) and f.citation.material_id is not None
    }


def _without_material(verdict: Verdict, material_id: MaterialId) -> Verdict:
    def cites(finding: Finding) -> bool:
        citation = finding.citation
        return isinstance(citation, MaterialCitation) and citation.material_id == material_id

    findings = tuple(
        Finding(f.source, Outcome.UNVERIFIABLE) if cites(f) else f for f in verdict.findings
    )
    materials = next((f.outcome for f in findings if f.source is Source.MATERIALS), None)
    web = next((f.outcome for f in findings if f.source is Source.WEB), None)
    outcome = verdict.outcome if materials is None else combined(materials, web)
    return replace(verdict, findings=findings, outcome=outcome)
