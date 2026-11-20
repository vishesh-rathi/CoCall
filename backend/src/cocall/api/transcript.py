"""Panel routes for a meeting's Transcript: the stored record, and live Utterances as they finish.

Catch-up is subscribe-then-fetch: the Panel opens the live websocket, waits for `subscribed`,
then fetches the stored Transcript and merges the two by Utterance id. Nothing said after the
subscription can be missed, and anything in both is shown once.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, WebSocket, status
from pydantic import BaseModel

from cocall.api.deps import CurrentUser, ServicesDep, get_services, signed_in_user
from cocall.meetings import Meeting, MeetingNotFoundError
from cocall.transcript.live import SubscriberFellBehindError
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


@router.websocket("/{meeting_id}/transcript/live")
async def live_transcript(websocket: WebSocket, meeting_id: UUID) -> None:
    """Sends `subscribed`, then each Utterance of the meeting as it is stored."""
    meeting = await _meeting_for_websocket(websocket, meeting_id)
    if meeting is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    async with get_services(websocket).live.subscribe(meeting.id) as utterances:
        await websocket.send_json({"type": "subscribed"})
        async with anyio.create_task_group() as connection:
            connection.start_soon(_send_live, websocket, utterances, connection.cancel_scope)
            await _until_panel_leaves(websocket)
            connection.cancel_scope.cancel()


async def _meeting_for_websocket(websocket: WebSocket, meeting_id: UUID) -> Meeting | None:
    """The meeting, if the session cookie's user may see it (ADR 0002); None refuses alike."""
    services = get_services(websocket)
    user = await signed_in_user(websocket, services.users)
    if user is None:
        return None
    try:
        return await services.meetings.get_for(user, meeting_id)
    except MeetingNotFoundError:
        return None


async def _send_live(
    websocket: WebSocket, utterances: AsyncIterator[Utterance], done: anyio.CancelScope
) -> None:
    try:
        async for utterance in utterances:
            view = UtteranceView.of(utterance).model_dump(mode="json")
            await websocket.send_json({"type": "utterance", "utterance": view})
    except SubscriberFellBehindError:
        # The Panel reconnects and catches up from the stored Transcript.
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
    done.cancel()


async def _until_panel_leaves(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass
