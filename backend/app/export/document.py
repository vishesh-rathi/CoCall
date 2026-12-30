"""What every export format shows, worded once: the title, the meeting's details, and one
section per transcript (native, code-mixed or both)."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from urllib.parse import urlsplit, urlunsplit

from babel import Locale, UnknownLocaleError

from app.core.ist import format_ist
from app.export.model import ExportEntry, TranscriptExport
from app.transcript.model import Script

TITLE = "Meeting Transcription"
TRANSLATION_LABEL = "English:"
NOTHING_SAID = "Nothing was said in this meeting."
AI_NOTE = (
    "Prepared by AI (transcription, clean-up and any translation), and CoCall's own lines are "
    "AI-generated, so it can contain mistakes. Check anything important against the recording "
    "or the source material before relying on it."
)
"""The last detail row of every export (ADR 0016)."""

_SCRIPT_NAMES = {
    Script.NATIVE: "Native script",
    Script.CODE_MIXED: "Code-mixed (Latin script)",
}
_SECTION_HEADINGS = {
    Script.NATIVE: "Native transcript",
    Script.CODE_MIXED: "Code-mixed transcript",
}


@dataclass(frozen=True, slots=True)
class ShownUtterance:
    """One entry as shown: its time in IST, its text and any translation."""

    time: str
    text: str
    translation: str | None


@dataclass(frozen=True, slots=True)
class SpeakerTurn:
    """Consecutive entries by one speaker, whose name is shown once above them."""

    speaker: str
    utterances: list[ShownUtterance]


@dataclass(frozen=True, slots=True)
class TranscriptSection:
    """The whole Transcript in one script, under its own heading."""

    heading: str
    turns: list[SpeakerTurn]


def _without_secrets(url: str) -> str:
    """The meeting link without its query or fragment, where a Zoom passcode (`?pwd=`) rides:
    an export is passed around, and the link still finds the meeting (security review F12)."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


MEETING_LINK = "Meeting link"


def detail_rows(export: TranscriptExport) -> list[tuple[str, str]]:
    """The meeting's details as (label, value) rows, in reading order."""
    meeting, options = export.details, export.options
    rows = [("Platform", meeting.platform), (MEETING_LINK, _without_secrets(meeting.url))]
    started, ended = _span(export)
    if started is not None and ended is not None:
        rows += [
            ("Started", format_ist(started)),
            ("Ended", format_ist(ended)),
            ("Duration", _duration(ended - started)),
        ]
    speakers = dict.fromkeys(entry.speaker for entry in export.entries)
    if meeting.owner:
        rows.append(("Owner", meeting.owner))
    rows.append(("Participants", ", ".join(speakers) or "None"))
    if export.languages:
        rows.append(("Languages", ", ".join(_language_name(tag) for tag in export.languages)))
    rows.append(("Transcripts", ", then ".join(_SCRIPT_NAMES[s] for s in options.scripts)))
    if options.include_translation:
        rows.append(("Translation", "English, below each Utterance"))
    rows.append(("Exported", format_ist(export.exported_at)))
    if export.uncleaned:
        rows.append(("Incomplete", _incomplete(export)))
    rows.append(("Note", AI_NOTE))
    return [(label, _printable(value)) for label, value in rows]


def _incomplete(export: TranscriptExport) -> str:
    missing = "clean-up or translation" if export.options.include_translation else "clean-up"
    return (
        f"{export.uncleaned} of {len(export.entries)} Utterances are shown as spoken, without "
        f"{missing}, because the AI couldn't be reached for them. Download again to complete it."
    )


_UNPRINTABLE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)


def _printable(text: str) -> str:
    """Without control characters, which pasted chat can hold and a Word file can't."""
    return _UNPRINTABLE.sub("", text)


def transcript_sections(export: TranscriptExport) -> list[TranscriptSection]:
    return [
        TranscriptSection(_SECTION_HEADINGS[script], _speaker_turns(export, script))
        for script in export.options.scripts
    ]


def _speaker_turns(export: TranscriptExport, script: Script) -> list[SpeakerTurn]:
    turns = groupby(export.entries, key=lambda entry: (entry.speaker_key, entry.speaker))
    return [
        SpeakerTurn(_printable(speaker), [_shown(entry, script) for entry in entries])
        for (_, speaker), entries in turns
    ]


def _shown(entry: ExportEntry, script: Script) -> ShownUtterance:
    translation = None if entry.translation is None else _printable(entry.translation)
    return ShownUtterance(
        format_ist(entry.started_at), _printable(entry.texts[script]), translation
    )


def _span(export: TranscriptExport) -> tuple[datetime | None, datetime | None]:
    """When the meeting ran: the bridge's times, else the first and last thing said."""
    entries = export.entries
    started = export.details.started_at or (entries[0].started_at if entries else None)
    ended = export.details.ended_at or (entries[-1].started_at if entries else None)
    return started, ended


def _duration(span: timedelta) -> str:
    minutes = round(span.total_seconds() / 60)
    if minutes == 0:
        return "Under a minute"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _language_name(tag: str) -> str:
    try:
        return Locale.parse(tag, sep="-").get_language_name("en") or tag
    except UnknownLocaleError:
        return tag
