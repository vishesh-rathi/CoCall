"""Panel routes for a meeting's Transcript: the stored record, and live Utterances as they finish.

Catch-up is subscribe-then-fetch: the Panel opens the live websocket, waits for `subscribed`,
then fetches the stored Transcript and merges the two by Utterance id. Nothing said after the
subscription can be missed, and anything in both is shown once.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from cocall.api.deps import CurrentUser, ServicesDep
from cocall.meetings import MeetingNotFoundError
from cocall.transcript.model import Transcript, Utterance, UtteranceId


class UtteranceView(BaseModel):
    id: UtteranceId
    speaker: str
    started_at: datetime
    ended_at: datetime
    text: str
    language: str | None

    @classmethod
    def of(cls, utterance: Utterance) -> "UtteranceView":
        if utterance.id is None:
            raise ValueError("Only stored Utterances reach the Panel")
        return cls(
            id=utterance.id,
            speaker=utterance.participant.name,
            started_at=utterance.started_at,
            ended_at=utterance.ended_at,
            text=utterance.text,
            language=utterance.language,
        )


class TranscriptView(BaseModel):
    meeting_id: UUID
    utterances: list[UtteranceView]

    @classmethod
    def of(cls, transcript: Transcript) -> "TranscriptView":
        return cls(
            meeting_id=transcript.meeting_id,
            utterances=[UtteranceView.of(u) for u in transcript.utterances],
        )


router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/transcript")
async def get_transcript(
    meeting_id: UUID, user: CurrentUser, services: ServicesDep
) -> TranscriptView:
    try:
        meeting = await services.meetings.get_for(user, meeting_id)
    except MeetingNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meeting") from error
    return TranscriptView.of(await services.transcripts.transcript(meeting.id))
