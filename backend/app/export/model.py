from dataclasses import dataclass
from datetime import datetime

from app.transcript.model import Script


@dataclass(frozen=True, slots=True)
class MeetingDetails:
    """What the export states about the meeting itself, beyond its Transcript."""

    platform: str
    url: str
    owner: str
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True, slots=True)
class ExportOptions:
    scripts: tuple[Script, ...]
    """The transcripts included, each in a section of its own, in this order."""
    include_translation: bool


@dataclass(frozen=True, slots=True)
class ExportEntry:
    """One Utterance, made readable: fillers and false starts removed, figures as spoken."""

    speaker_key: str
    """Tells apart two people of the same name."""
    speaker: str
    started_at: datetime
    texts: dict[Script, str]
    """The Utterance in each of the export's scripts."""
    translation: str | None = None
    uncleaned: bool = False
    """As spoken because the model couldn't be reached for it, so with its fillers and without
    the translation asked for."""


@dataclass(frozen=True, slots=True)
class TranscriptExport:
    details: MeetingDetails
    options: ExportOptions
    exported_at: datetime
    entries: tuple[ExportEntry, ...]
    languages: tuple[str, ...]
    """Language tags heard, in the order first heard."""

    @property
    def uncleaned(self) -> int:
        """How many entries the model couldn't be reached for."""
        return sum(entry.uncleaned for entry in self.entries)
