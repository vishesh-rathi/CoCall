"""The Verifier's decision-model gates: two around the spotter (ADR 0011), worded as measured in
ticket 25 (`backend/evals/decision_models/score.py`), and one before a Correction, measured in
`backend/evals/same_subject/`."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.llm import DecisionModel, ModelError
from app.privacy import POLICY, Check, Policy
from app.transcript.model import Utterance
from app.verifier.model import MaterialCitation
from app.verifier.spotting import line

log = logging.getLogger(__name__)


class ClaimKind(StrEnum):
    CONFIDENTIAL = "confidential"
    PUBLIC_CHECKABLE = "public_checkable"
    NOT_CHECKABLE = "not_checkable"


_CLAIM_INSTRUCTIONS = (
    "This is one turn of an Indian B2B sales call, in English or Hinglish, with earlier turns "
    "for context. Does the LAST turn contain a Claim: a statement presented as fact about the "
    "seller's offering, the deal, the companies or people on the call, or the wider world? "
    "Opinions, plans, promises, offers, questions, hypotheticals, greetings, small talk and "
    "filler are not Claims."
)
_CLAIM_TRUE = "The last turn presents at least one thing as fact."
_CLAIM_FALSE = "The last turn is only opinion, plan, promise, question, greeting or filler."

_KIND_INSTRUCTIONS = (
    "A Claim made on a sales call, with the meeting's parties. Decide whether it is safe and "
    "useful to check on the public web. Privacy first: anything that reveals something about "
    "the parties is confidential, even when a party or a customer named is a famous public "
    "company."
)
_KIND_CRITERIA: dict[str, str] = {
    ClaimKind.CONFIDENTIAL: (
        "About the parties to this call: the seller, the client, their people, prices, terms, "
        "plans, numbers, customers, partners, or this deal."
    ),
    ClaimKind.PUBLIC_CHECKABLE: (
        "About the wider world, checkable on reputable public sources, and revealing nothing "
        "about the parties."
    ),
    ClaimKind.NOT_CHECKABLE: (
        "Presented as fact but neither about the parties nor verifiable publicly."
    ),
}


SUBJECT_INSTRUCTIONS = (
    "A Claim made on a sales call, and a passage from a document shared for the call, quoted as "
    "contradicting it. Decide whether the quote is about exactly what the Claim is about: the "
    "same company, product, plan or tier, module, region, customer segment, condition, and "
    "period or version, and the same kind of figure (unit, list or negotiated price, with or "
    "without tax). Read the whole passage: a heading or a neighbouring line may show the quote "
    "is about something else. A different language or wording for the same thing is the same. "
    "If it may be about something else, or it isn't clear, it is not the same."
)
SUBJECT_TRUE = "The quote is about exactly what the Claim is about, so it can correct it."
SUBJECT_FALSE = (
    "The quote is, or may be, about something else: another plan, product, period, region, "
    "unit, company or condition."
)


def subject_state(claim: str, citation: MaterialCitation) -> str:
    return (
        f"Claim: {claim}\n\nDocument: {citation.filename}, {citation.location}\n"
        f"Passage:\n{citation.passage}\n\nQuoted as contradicting the Claim:\n{citation.quote}"
    )


@dataclass(frozen=True, slots=True)
class Routing:
    kind: ClaimKind
    web_eligible: bool


_UNROUTED = Routing(ClaimKind.CONFIDENTIAL, web_eligible=False)
"""When call 2 fails: checked against Materials, never searched on the web."""


@dataclass(frozen=True, slots=True)
class Gates:
    claim_model: DecisionModel
    claim_threshold: float
    web_model: DecisionModel
    web_threshold: float
    subject_model: DecisionModel
    subject_threshold: float
    policy: Policy = POLICY
    """What a gate's failure means (`Check.CLAIM_GATE`, `WEB_GATE`, `SUBJECT_GATE`)."""

    async def may_hold_claim(self, utterance: Utterance, context: Sequence[Utterance]) -> bool:
        """Call 1. A failure lets the Utterance through as the policy has it (it does: a missed
        Claim is never caught later)."""
        earlier = "\n".join(line(u) for u in context) or "(none)"
        try:
            p = await self.claim_model.probability(
                task="gate-claim",
                state=f"Earlier turns:\n{earlier}\n\nLast turn:\n{line(utterance)}",
                instructions=_CLAIM_INSTRUCTIONS,
                true=_CLAIM_TRUE,
                false=_CLAIM_FALSE,
            )
        except ModelError:
            through = self.policy.fails_open(Check.CLAIM_GATE)
            log.warning(
                "Claim gate failed; %s Utterance %s",
                "spotting" if through else "skipping",
                utterance.id,
                exc_info=True,
            )
            return through
        return p >= self.claim_threshold

    async def route(self, claim: str, said: Utterance, participants: Sequence[str]) -> Routing:
        """Call 2. Only public and checkable at the threshold or above is Web-eligible. A
        failure keeps the Claim off the web, as the policy has it."""
        try:
            probabilities = await self.web_model.choice(
                task="gate-web",
                state=(
                    f"Meeting participants: {', '.join(participants)}\n"
                    f"Said: {line(said)}\nClaim: {claim}"
                ),
                instructions=_KIND_INSTRUCTIONS,
                criteria=_KIND_CRITERIA,
            )
        except ModelError:
            if self.policy.fails_open(Check.WEB_GATE):
                log.warning("Web gate failed; Claim goes to the web", exc_info=True)
                return Routing(ClaimKind.PUBLIC_CHECKABLE, web_eligible=True)
            log.warning("Web gate failed; Claim stays off the web", exc_info=True)
            return _UNROUTED
        kind = ClaimKind(max(probabilities, key=lambda k: probabilities[k]))
        eligible = probabilities.get(ClaimKind.PUBLIC_CHECKABLE, 0.0) >= self.web_threshold
        return Routing(kind, web_eligible=eligible)

    async def same_subject(self, claim: str, citation: MaterialCitation) -> bool:
        """Call 3, for a would-be Correction only: whether the quote is about the same thing as
        the Claim (same plan, product, period…). A failure keeps the Correction back, as the
        policy has it."""
        try:
            p = await self.subject_model.probability(
                task="gate-subject",
                state=subject_state(claim, citation),
                instructions=SUBJECT_INSTRUCTIONS,
                true=SUBJECT_TRUE,
                false=SUBJECT_FALSE,
            )
        except ModelError:
            through = self.policy.fails_open(Check.SUBJECT_GATE)
            log.warning(
                "Subject check failed; %s",
                "Correction anyway" if through else "no Correction",
                exc_info=True,
            )
            return through
        return p >= self.subject_threshold
