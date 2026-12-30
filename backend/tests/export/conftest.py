from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.export import ExportOptions, MeetingDetails
from app.transcript.model import Participant, Script, Transcript, Utterance

MEETING = uuid4()
START = datetime(2026, 11, 20, 11, 33, 26, tzinfo=UTC)
"""17:03:26 in India."""
ASHA = Participant("p1", "Asha Rao")
BEN = Participant("p2", "Ben Cole")
DETAILS = MeetingDetails(
    platform="Google Meet",
    url="https://meet.google.com/abc-defg-hij",
    owner="Asha Rao",
    started_at=START,
    ended_at=START + timedelta(minutes=12, seconds=4),
)
EXPORTED_AT = datetime(2026, 11, 20, 12, 40, tzinfo=UTC)


def said(
    who: Participant,
    at_s: float,
    text: str,
    language: str = "hi-IN",
    code_mixed: str | None = None,
) -> Utterance:
    at = START + timedelta(seconds=at_s)
    return Utterance(MEETING, who, at, at + timedelta(seconds=2), text, language, code_mixed)


def transcript(*utterances: Utterance) -> Transcript:
    return Transcript(MEETING, utterances)


def options(*scripts: Script, translation: bool = False) -> ExportOptions:
    return ExportOptions(scripts or (Script.NATIVE,), translation)
