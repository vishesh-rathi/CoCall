from dataclasses import dataclass
from enum import StrEnum

from app.materials import MaterialId
from app.transcript.model import MeetingId, UtteranceId

type VerdictId = int


class Outcome(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"
    CONFLICTING = "conflicting"
    """Conflicting Sources: a Material and a Trusted Source settle the Claim differently."""


SHOWN = (Outcome.CONTRADICTED, Outcome.SUPPORTED, Outcome.CONFLICTING)
"""The outcomes the Panel shows; Unverifiable Verdicts are kept but never shown."""


class Source(StrEnum):
    MATERIALS = "materials"
    WEB = "web"


@dataclass(frozen=True, slots=True)
class MaterialCitation:
    material_id: MaterialId | None
    """None for Verdicts given before Materials were retrieved."""
    filename: str
    location: str
    passage: str
    """The retrieved passage, which holds `quote` verbatim."""
    quote: str


@dataclass(frozen=True, slots=True)
class WebCitation:
    url: str
    domain: str
    title: str
    quote: str
    """Found on the fetched page, not only in a search snippet."""
    published: str | None
    """The date the page gives for its figure."""
    trust_reason: str


@dataclass(frozen=True, slots=True)
class Finding:
    """What one Source says of a Claim. A Correction only ever comes with Contradicted and a
    Citation whose quote was found where it claims to be: the guards see to it."""

    source: Source
    outcome: Outcome
    citation: MaterialCitation | WebCitation | None = None
    correction: str | None = None


@dataclass(frozen=True, slots=True)
class Verdict:
    """The Verifier's outcome for one Claim in an Utterance, computed from its Findings."""

    meeting_id: MeetingId
    utterance_id: UtteranceId
    claim: str
    outcome: Outcome | None
    """None while it waits for the post-call pass."""
    findings: tuple[Finding, ...] = ()
    web_eligible: bool = False
    specific: bool = True
    """Holds a number, date or named thing, so it is judged live."""
    awaiting_indexing: bool = False
    """Unverifiable while a Material was still Indexing: judged again once it is Ready."""
    id: VerdictId | None = None

    @property
    def correction(self) -> str | None:
        if self.outcome is not Outcome.CONTRADICTED:
            return None
        return next((f.correction for f in self.findings if f.correction), None)

    def finding(self, source: Source) -> Finding | None:
        return next((f for f in self.findings if f.source is source), None)


def combined(materials: Outcome, web: Outcome | None) -> Outcome:
    """The Verdict from the two Findings (ADR 0012): one that settles nothing defers to the
    other, and two that settle it differently are Conflicting Sources."""
    if web is None or web is Outcome.UNVERIFIABLE:
        return materials
    if materials is Outcome.UNVERIFIABLE or materials is web:
        return web
    return Outcome.CONFLICTING
