"""Frontend routes for a meeting's Transcript: the stored record, and live Utterances as finished,
with the Verifier's shown Verdicts alongside and, with voice on, what the Agent's voice is doing.

Catch-up is subscribe-then-fetch: the frontend opens the live websocket, waits for `subscribed`,
then fetches the stored Transcript and Verdicts and merges each by id. Nothing after the
subscription can be missed, and anything in both is shown once.

Access is checked again every `meetings.ACCESS_RECHECK_S` while the websocket is open, so a Delegate
removed, or a meeting moved to the Trash, stops reaching its viewers (security review F10).
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel

from app.accounts import User
from app.api.deps import (
    PanelEvent,
    Services,
    ServicesDep,
    ViewerRefusedError,
    VisibleMeeting,
    get_services,
    websocket_viewer,
)
from app.api.routes.artifacts import ArtifactView
from app.api.routes.verdicts import VerdictView
from app.artifacts import Artifact
from app.transcript.live import Change, SubscriberFellBehindError
from app.transcript.model import Script, Transcript, Utterance, UtteranceId
from app.verifier import SHOWN, Verdict
from app.voice import VoiceState


class UtteranceView(BaseModel):
    id: UtteranceId
    speaker: str
    speaker_key: str
    """The participant's key from the meeting bridge: who said it, whatever their name."""
    started_at: datetime
    ended_at: datetime
    text: str
    """Native script, as transcribed."""
    code_mixed_text: str
    """Latin script; the native text when no transliteration is available."""
    language: str | None
    by_agent: bool
    """Spoken by the Agent itself, shown as the Agent's."""

    @classmethod
    def of(cls, utterance: Utterance) -> "UtteranceView":
        if utterance.id is None:
            raise ValueError("Only stored Utterances reach the frontend")
        return cls(
            id=utterance.id,
            speaker=utterance.participant.name,
            speaker_key=utterance.participant.key,
            started_at=utterance.started_at,
            ended_at=utterance.ended_at,
            text=utterance.text,
            code_mixed_text=utterance.text_in(Script.CODE_MIXED),
            language=utterance.language,
            by_agent=utterance.by_agent,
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


class _UtteranceMessage(BaseModel):
    type: Literal["utterance"] = "utterance"
    utterance: UtteranceView


class _VerdictMessage(BaseModel):
    type: Literal["verdict"] = "verdict"
    verdict: VerdictView


class _VoiceMessage(BaseModel):
    type: Literal["voice"] = "voice"
    state: VoiceState


class _ArtifactMessage(BaseModel):
    type: Literal["artifact"] = "artifact"
    artifact: ArtifactView


class _PanelChanged(BaseModel):
    type: Change


class _Ping(BaseModel):
    type: Literal["ping"] = "ping"


type _LiveMessage = (
    _UtteranceMessage | _VerdictMessage | _VoiceMessage | _ArtifactMessage | _PanelChanged | _Ping
)

PING_INTERVAL_S = 15.0
"""A browser can't see a dead connection (a laptop woken, a network changed) by itself: hearing
nothing for a few of these, the frontend reconnects."""

router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/transcript")
async def get_transcript(meeting: VisibleMeeting, services: ServicesDep) -> TranscriptView:
    return TranscriptView.of(await services.transcripts.transcript(meeting.id))


@router.websocket("/{meeting_id}/transcript/live")
async def live_transcript(websocket: WebSocket, meeting_id: UUID) -> None:
    """Sends `subscribed`, then each Utterance as it is stored, each shown Verdict and each
    Artifact as its status changes; with voice on, the voice state now and as it changes
    (`{"type": "voice", "state": "speaking"}`); and a `ping` every `PING_INTERVAL_S`."""
    try:
        viewer, meeting = await websocket_viewer(websocket, meeting_id)
    except ViewerRefusedError as refused:
        # Accepted before refusing: a socket closed during the handshake is an HTTP 403, which a
        # browser reports as 1006, the same as the backend being down, so it would retry forever.
        # Nothing is sent before the close.
        await websocket.accept()
        await websocket.close(code=refused.close_code)
        return
    await websocket.accept()
    services = get_services(websocket)
    async with services.feed.subscribe(meeting.id) as events:
        await websocket.send_json({"type": "subscribed"})
        if meeting.voice:
            await _send(websocket, _VoiceMessage(state=services.voice.state(meeting.id)))
        async with anyio.create_task_group() as connection:
            done = connection.cancel_scope
            for messages in (_messages(events), _pings()):
                connection.start_soon(_send_live, websocket, messages, done)
            connection.start_soon(_close_once_hidden, websocket, services, viewer, meeting.id, done)
            await _until_frontend_leaves(websocket)
            connection.cancel_scope.cancel()


async def _close_once_hidden(
    websocket: WebSocket,
    services: Services,
    viewer: User,
    meeting_id: UUID,
    done: anyio.CancelScope,
) -> None:
    await services.meetings.until_hidden(viewer, meeting_id)
    # Stop the senders first, so nothing is sent after the close.
    done.cancel()
    with anyio.CancelScope(shield=True):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)


async def _messages(events: AsyncIterator[PanelEvent]) -> AsyncIterator[_LiveMessage]:
    async for event in events:
        if message := _message(event):
            yield message


def _message(event: PanelEvent) -> _LiveMessage | None:
    """How the Panel is told; None for a Verdict it doesn't show."""
    match event:
        case Utterance():
            return _UtteranceMessage(utterance=UtteranceView.of(event))
        case Verdict():
            shown = event.outcome in SHOWN
            return _VerdictMessage(verdict=VerdictView.of(event)) if shown else None
        case VoiceState():
            return _VoiceMessage(state=event)
        case Artifact():
            return _ArtifactMessage(artifact=ArtifactView.of(event))
        case Change():
            return _PanelChanged(type=event)


async def _pings() -> AsyncIterator[_LiveMessage]:
    while True:
        await anyio.sleep(PING_INTERVAL_S)
        yield _Ping()


async def _send(websocket: WebSocket, message: _LiveMessage) -> None:
    await websocket.send_json(message.model_dump(mode="json"))


async def _send_live(
    websocket: WebSocket, messages: AsyncIterator[_LiveMessage], done: anyio.CancelScope
) -> None:
    try:
        async for message in messages:
            await _send(websocket, message)
    except SubscriberFellBehindError:
        # The frontend reconnects and catches up from the stored Transcript. The other senders
        # stop first, as in `_close_once_hidden`: one sending after the close would raise.
        done.cancel()
        with anyio.CancelScope(shield=True):
            await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
    except WebSocketDisconnect:
        pass
    done.cancel()


async def _until_frontend_leaves(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass
