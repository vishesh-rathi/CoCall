import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

type MeetingId = UUID
type UtteranceId = int

_LANGUAGE_TAG = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?")


def language_tag(value: str | None) -> str | None:
    """`value` if it is a language tag such as `hi-IN`, otherwise None (language unknown)."""
    if value is None or not _LANGUAGE_TAG.fullmatch(value):
        return None
    return value


_SARVAM_CODES = {"or": "od"}
"""Odia is `or` in ISO 639-1 but `od-IN` to Sarvam."""


def indian_language(value: str | None) -> str | None:
    """A language tag as Sarvam names the language in India (`hi` or `hi-Latn` as `hi-IN`),
    whether or not it knows that language; None if `value` isn't a language tag."""
    tag = language_tag(value)
    if tag is None:
        return None
    primary = tag.split("-")[0].lower()
    return f"{_SARVAM_CODES.get(primary, primary)}-IN"


@dataclass(frozen=True, slots=True)
class Participant:
    """A person in a meeting as identified by the meeting bridge."""

    key: str
    name: str


class Script(StrEnum):
    NATIVE = "native"
    """Every word in the script of the language spoken, English loanwords included, as Saaras
    transcribes it."""
    CODE_MIXED = "code_mixed"
    """Every word in Latin script, as Hinglish is typed."""


@dataclass(frozen=True, slots=True)
class Utterance:
    meeting_id: MeetingId
    participant: Participant
    started_at: datetime
    ended_at: datetime
    text: str
    """As transcribed, in the native script."""
    language: str | None
    code_mixed_text: str | None = None
    """`text` in Latin script; None until it is transliterated, or if that failed."""
    by_agent: bool = False
    """Spoken by the Agent itself (ADR 0015): its answer, never a participant's words."""
    id: UtteranceId | None = field(default=None, compare=False)
    """Assigned when the Transcript stores it; identity, not content, so equality ignores it."""

    def text_in(self, script: Script) -> str:
        if script is Script.CODE_MIXED and self.code_mixed_text is not None:
            return self.code_mixed_text
        return self.text


@dataclass(frozen=True, slots=True)
class Transcript:
    """A meeting's Utterances as spoken, ordered by when each started."""

    meeting_id: MeetingId
    utterances: tuple[Utterance, ...]


class UtteranceSink(Protocol):
    """Where finalized Utterances go: storage, live push to the frontend, etc."""

    async def accept(self, utterance: Utterance) -> None: ...
