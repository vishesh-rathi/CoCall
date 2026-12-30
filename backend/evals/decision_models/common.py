"""The labelled set for ticket 25: Utterances, the meetings they come from, and file locations."""

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

DATA = Path(__file__).parent / "data"
UTTERANCES = DATA / "utterances.jsonl"
MEETINGS = DATA / "meetings.json"
LABELS = DATA / "labels"
REVIEW = DATA / "review.csv"
SETTLED = DATA / "settled.jsonl"
RESULTS = DATA / "results"

ClaimKind = Literal["confidential", "public_checkable", "not_checkable"]
CLAIM_KINDS: tuple[ClaimKind, ...] = ("confidential", "public_checkable", "not_checkable")
CONTEXT_TURNS = 3
"""Earlier turns of the same meeting shown with an Utterance, as the live spotter sees them."""

# Two independent labellers (ticket 25); neither is a candidate decision model.
LABELLERS = ("anthropic/claude-sonnet-5.5", "anthropic/claude-haiku-5.5")


class Participant(BaseModel):
    name: str
    company: str
    role: str


class Meeting(BaseModel):
    seller: str
    client: str
    participants: list[Participant]

    def describe(self) -> str:
        people = "; ".join(f"{p.name} ({p.role}, {p.company})" for p in self.participants)
        return f"Seller: {self.seller}. Client: {self.client}. Participants: {people}."


class ScriptClaim(BaseModel):
    text: str
    label: ClaimKind


class LabelledUtterance(BaseModel):
    id: str
    source: str
    meeting: str
    speaker: str
    language: str
    text: str
    contains_claim: bool | None
    """None for real Utterances, which have no script label."""
    claims: list[ScriptClaim]
    note: str | None = None

    def line(self) -> str:
        return f"{self.speaker}: {self.text}"


class ClaimLabel(BaseModel):
    label: ClaimKind
    reason: str


class ModelLabel(BaseModel):
    """One labeller's labels for one Utterance: call 1, and call 2 per script Claim, in order."""

    id: str
    contains_claim: bool
    reason: str
    claims: list[ClaimLabel]


def load_utterances() -> list[LabelledUtterance]:
    return [LabelledUtterance.model_validate_json(line) for line in _lines(UTTERANCES)]


def load_meetings() -> dict[str, Meeting]:
    raw: dict[str, object] = json.loads(MEETINGS.read_text())
    return {key: Meeting.model_validate(value) for key, value in raw.items()}


def context_of(
    utterance: LabelledUtterance, utterances: Sequence[LabelledUtterance]
) -> list[LabelledUtterance]:
    """The turns just before `utterance` in its meeting; hard cases stand alone."""
    if utterance.source == "hard":
        return []
    same = [u for u in utterances if u.meeting == utterance.meeting]
    index = next(i for i, u in enumerate(same) if u.id == utterance.id)
    return same[max(0, index - CONTEXT_TURNS) : index]


def labels_path(model_id: str) -> Path:
    return LABELS / f"{model_id.replace('/', '__')}.jsonl"


def load_model_labels(model_id: str) -> dict[str, ModelLabel]:
    path = labels_path(model_id)
    if not path.exists():
        return {}
    labels = (ModelLabel.model_validate_json(line) for line in _lines(path))
    return {label.id: label for label in labels}


def _lines(path: Path) -> Iterable[str]:
    return (line for line in path.read_text().splitlines() if line.strip())
