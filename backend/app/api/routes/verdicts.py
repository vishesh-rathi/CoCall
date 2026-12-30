"""Frontend route for the Verdicts the Panel shows: Corrections, Supported Claims and Conflicting
Sources, each with its Findings and their Citations.

They also arrive live over the Transcript websocket; this is the catch-up, like the Transcript's.
Unverifiable Verdicts are kept but never shown. Only the Owner and Delegates see any (ADR 0003).
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import ServicesDep, VisibleMeeting
from app.transcript.model import UtteranceId
from app.verifier import SHOWN, Finding, MaterialCitation, Outcome, Source, Verdict, VerdictId


class MaterialCitationView(BaseModel):
    kind: Literal["material"] = "material"
    material_id: UUID | None
    filename: str
    location: str
    passage: str
    quote: str


class WebCitationView(BaseModel):
    kind: Literal["web"] = "web"
    url: str
    domain: str
    title: str
    quote: str
    published: str | None
    trust_reason: str


class FindingView(BaseModel):
    source: Source
    outcome: Outcome
    citation: MaterialCitationView | WebCitationView | None
    correction: str | None

    @classmethod
    def of(cls, finding: Finding) -> "FindingView":
        match finding.citation:
            case None:
                citation = None
            case MaterialCitation() as cited:
                citation = MaterialCitationView.model_validate(cited, from_attributes=True)
            case cited:
                citation = WebCitationView.model_validate(cited, from_attributes=True)
        return cls(
            source=finding.source,
            outcome=finding.outcome,
            citation=citation,
            correction=finding.correction,
        )


class VerdictView(BaseModel):
    id: VerdictId
    utterance_id: UtteranceId
    claim: str
    outcome: Outcome
    correction: str | None
    findings: list[FindingView]
    """Only those that settle the Claim: an Unverifiable Finding has nothing to show."""

    @classmethod
    def of(cls, verdict: Verdict) -> "VerdictView":
        if verdict.id is None or verdict.outcome is None:
            raise ValueError("Only stored, judged Verdicts reach the frontend")
        return cls(
            id=verdict.id,
            utterance_id=verdict.utterance_id,
            claim=verdict.claim,
            outcome=verdict.outcome,
            correction=verdict.correction,
            findings=[
                FindingView.of(f) for f in verdict.findings if f.outcome is not Outcome.UNVERIFIABLE
            ],
        )


router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/verdicts")
async def list_verdicts(meeting: VisibleMeeting, services: ServicesDep) -> list[VerdictView]:
    trashed = await services.materials.deleted_ids(meeting.id)
    verdicts = await services.verdicts.of_meeting(meeting.id, *SHOWN, trashed=trashed)
    return [VerdictView.of(verdict) for verdict in verdicts]
