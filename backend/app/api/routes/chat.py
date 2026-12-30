"""For the Owner and Delegates: muting the Agent's answers in meeting chat (security review F5)."""

import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import ServicesDep, VisibleMeeting
from app.api.errors import MEETING_OVER
from app.meetings import MeetingOverError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/meetings")


class ChatAnswers(BaseModel):
    muted: bool


@router.get("/{meeting_id}/chat")
async def chat_answers(meeting: VisibleMeeting, services: ServicesDep) -> ChatAnswers:
    """Whether the Agent answers `@CoCall` in the meeting's chat."""
    return ChatAnswers(muted=services.invocations.is_muted(meeting.id))


@router.post("/{meeting_id}/chat/mute")
async def mute_chat_answers(
    body: ChatAnswers, meeting: VisibleMeeting, services: ServicesDep
) -> ChatAnswers:
    """Mute (or unmute) the Agent's answers in meeting chat: muted, it ignores `@CoCall` until
    unmuted. It still transcribes, and its voice, if on, still answers aloud."""
    try:
        async with services.meetings.changing_mutes(meeting.id, chat=body.muted):
            services.invocations.mute(meeting.id, body.muted)
            services.panel_changes.publish(meeting.id, "chat_changed")
    except MeetingOverError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, MEETING_OVER) from error
    log.info("Chat answers of meeting %s %s", meeting.id, "muted" if body.muted else "unmuted")
    return ChatAnswers(muted=services.invocations.is_muted(meeting.id))
