"""The voice page Recall's bot loads as the Agent's camera and microphone, and its websocket
(ADR 0015); both answer only a live meeting's voice token. For the host's team, muting the
Agent's voice (ticket 36). In development, a test tone."""

import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.api.deps import ServicesDep, VisibleMeeting, get_services
from app.api.errors import MEETING_OVER
from app.api.ingest import VOICE_PATH
from app.meetings import MeetingOverError
from app.voice import VoiceState, page_html

log = logging.getLogger(__name__)

router = APIRouter()
panel_router = APIRouter(prefix="/meetings")
development_router = APIRouter(prefix="/meetings")
_NO_VOICE = "This meeting was joined without voice."

_NO_SUCH_PAGE = "There's no voice page here."

# The page's URL is its voice token: kept out of caches and of any request the page makes.
_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


@router.get(VOICE_PATH + "/{voice_token}", response_class=HTMLResponse)
async def voice_page(voice_token: str, services: ServicesDep) -> HTMLResponse:
    if await services.meetings.voice_page_opened(voice_token) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_SUCH_PAGE)
    return HTMLResponse(page_html(), headers=_PAGE_HEADERS)


@router.websocket(VOICE_PATH + "/{voice_token}/ws")
async def voice_page_socket(websocket: WebSocket, voice_token: str) -> None:
    services = get_services(websocket)
    meeting = await services.meetings.voice_page_opened(voice_token)
    # The browser only sees the terminal 1008 code after a successful handshake.
    await websocket.accept()
    if meeting is None:
        log.warning("Refused a voice page connection: unknown token or meeting over")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    log.info("Voice page of meeting %s connected", meeting.id)
    try:
        await services.voice.serve_page(meeting.id, websocket)
    except WebSocketDisconnect:
        log.info("Voice page of meeting %s disconnected", meeting.id)


class MuteRequest(BaseModel):
    muted: bool


class VoiceView(BaseModel):
    state: VoiceState
    muted: bool


@panel_router.post("/{meeting_id}/voice/mute")
async def mute_voice(
    body: MuteRequest, meeting: VisibleMeeting, services: ServicesDep
) -> VoiceView:
    """Mute (or unmute) the Agent's voice: muting stops it at once and it ignores spoken
    questions until unmuted. It still transcribes and answers `@CoCall` in chat."""
    if not meeting.voice:
        raise HTTPException(status.HTTP_409_CONFLICT, _NO_VOICE)
    try:
        async with services.meetings.changing_mutes(meeting.id, voice=body.muted):
            await services.voice.mute(meeting.id, body.muted)
    except MeetingOverError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, MEETING_OVER) from error
    log.info("Voice of meeting %s %s", meeting.id, "muted" if body.muted else "unmuted")
    return VoiceView(
        state=services.voice.state(meeting.id), muted=services.voice.is_muted(meeting.id)
    )


@development_router.post("/{meeting_id}/voice/test-tone", status_code=status.HTTP_204_NO_CONTENT)
async def play_test_tone(meeting: VisibleMeeting, services: ServicesDep) -> None:
    """Two seconds of a soft tone through the meeting's voice page: checks the voice path."""
    if not meeting.voice:
        raise HTTPException(status.HTTP_409_CONFLICT, _NO_VOICE)
    if not await services.voice.play_test_tone(meeting.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The Agent's voice page isn't connected yet. Try again once it is in the call.",
        )
