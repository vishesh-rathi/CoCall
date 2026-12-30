"""What may happen to each kind of identifier, where it goes and who reads it back (ADR 0024).

One versioned `Policy`, separate from detection: detection says what a value is, the policy
what to do with it. `POLICY` is the one CoCall runs; a test pins its contents to its `version`,
so no change to it goes unnoticed.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from app.privacy.detection import Kind


class Destination(StrEnum):
    """Where text leaves the process for."""

    MODEL = "model"
    """A language model's request."""
    DECISION = "decision"
    """A decision model's request: only probabilities come back."""
    WEB_SEARCH = "web_search"
    """A web search query, sent whole."""
    KEYTERMS = "keyterms"
    """Keyterms for speech-to-text, sent whole in a URL."""
    TELEMETRY = "telemetry"
    """Traces exported to Langfuse."""


class Action(StrEnum):
    PSEUDONYMISE = "pseudonymise"
    """Replaced by a placeholder whose value comes back in what the model writes."""
    REDACT = "redact"
    """Replaced by a placeholder with nothing kept behind it."""
    BLOCK = "block"
    """The text doesn't go at all."""


class Audience(StrEnum):
    """Who an answer is for, which decides the Materials it may draw on and the identifiers
    restored in it."""

    MEETING = "meeting"
    """Everyone in the call: Shareable Materials only."""
    PANEL = "panel"
    """The Owner and Delegates in the Companion Panel: every Material."""


class Check(StrEnum):
    """A check whose own failure (a timeout, a model error) needs a decision."""

    REDACTION = "redaction"
    QUESTION_JUDGE = "question_judge"
    ANSWER_JUDGE = "answer_judge"
    SPOKEN_JUDGE = "spoken_judge"
    CLAIM_GATE = "claim_gate"
    WEB_GATE = "web_gate"
    SUBJECT_GATE = "subject_gate"
    INJECTION_SCREEN = "injection_screen"


class FailMode(StrEnum):
    OPEN = "open"
    """What was checked goes ahead: other checks still stand, and holding it back costs more."""
    CLOSED = "closed"
    """What was checked is held back."""


@dataclass(frozen=True, slots=True)
class Policy:
    version: str
    actions: Mapping[tuple[Kind, Destination], Action]
    restorable: Mapping[Audience, frozenset[Kind]]
    fail_modes: Mapping[Check, FailMode]

    def action(self, kind: Kind, destination: Destination) -> Action:
        return self.actions[kind, destination]

    def restores(self, kind: Kind, audience: Audience) -> bool:
        return kind in self.restorable[audience]

    def fails_open(self, check: Check) -> bool:
        return self.fail_modes[check] is FailMode.OPEN


def _actions() -> dict[tuple[Kind, Destination], Action]:
    actions: dict[tuple[Kind, Destination], Action] = {}
    for kind in Kind:
        secret = kind is Kind.CREDENTIAL
        for destination in (Destination.MODEL, Destination.DECISION, Destination.TELEMETRY):
            actions[kind, destination] = Action.REDACT if secret else Action.PSEUDONYMISE
        for destination in (Destination.WEB_SEARCH, Destination.KEYTERMS):
            actions[kind, destination] = Action.BLOCK
    return actions


POLICY = Policy(
    version="2",
    actions=MappingProxyType(_actions()),
    restorable=MappingProxyType(
        {
            # What a participant would read out to the room anyway; nothing that identifies a
            # person to the state or opens their money.
            Audience.MEETING: frozenset({Kind.PHONE, Kind.EMAIL, Kind.UPI}),
            Audience.PANEL: frozenset(Kind) - {Kind.CREDENTIAL},
        }
    ),
    fail_modes=MappingProxyType(
        {
            Check.REDACTION: FailMode.CLOSED,
            Check.QUESTION_JUDGE: FailMode.OPEN,
            Check.ANSWER_JUDGE: FailMode.CLOSED,
            Check.SPOKEN_JUDGE: FailMode.CLOSED,
            Check.CLAIM_GATE: FailMode.OPEN,
            Check.WEB_GATE: FailMode.CLOSED,
            Check.SUBJECT_GATE: FailMode.CLOSED,
            Check.INJECTION_SCREEN: FailMode.CLOSED,
        }
    ),
)
