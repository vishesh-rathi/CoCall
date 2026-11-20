from dataclasses import dataclass, replace
from datetime import datetime

from cocall.transcript.model import Participant, Transcript, Utterance


@dataclass(frozen=True, slots=True)
class SpokenTurn:
    """Consecutive Utterances by one speaker, joined as spoken."""

    speaker: Participant
    started_at: datetime
    text: str


def spoken_turns(transcript: Transcript, max_chars: int) -> list[SpokenTurn]:
    """Group consecutive Utterances by speaker, starting a new turn before one exceeds `max_chars`.

    The cap keeps every turn small enough to clean in one model request.
    """
    turns: list[SpokenTurn] = []
    for utterance in transcript.utterances:
        if turns and _continues(turns[-1], utterance, max_chars):
            turns[-1] = replace(turns[-1], text=f"{turns[-1].text} {utterance.text}")
        else:
            turns.append(SpokenTurn(utterance.participant, utterance.started_at, utterance.text))
    return turns


def _continues(turn: SpokenTurn, utterance: Utterance, max_chars: int) -> bool:
    same_speaker = turn.speaker.key == utterance.participant.key
    return same_speaker and len(turn.text) + 1 + len(utterance.text) <= max_chars
