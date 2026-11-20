"""Panel routes for meetings: join by link, list, and read one; all go through the access policy."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from cocall.api.deps import CurrentUser, ServicesDep
from cocall.meetings import Meeting, MeetingNotFoundError, UnsupportedMeetingUrlError
from cocall.recall import RecallError


class JoinRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class MeetingView(BaseModel):
    id: UUID
    platform: str
    url: str
    status: str
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None

    @classmethod
    def of(cls, meeting: Meeting) -> "MeetingView":
        return cls(
            id=meeting.id,
            platform=meeting.platform.value,
            url=meeting.url,
            status=meeting.status.value,
            created_at=meeting.created_at,
            started_at=meeting.started_at,
            ended_at=meeting.ended_at,
        )


router = APIRouter(prefix="/meetings")


@router.get("")
async def list_meetings(user: CurrentUser, services: ServicesDep) -> list[MeetingView]:
    return [MeetingView.of(m) for m in await services.meetings.visible_to(user)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def join_meeting(body: JoinRequest, user: CurrentUser, services: ServicesDep) -> MeetingView:
    try:
        meeting = await services.meetings.join(user, body.url)
    except UnsupportedMeetingUrlError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except RecallError as error:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Couldn't send CoCall to the meeting"
        ) from error
    return MeetingView.of(meeting)


@router.get("/{meeting_id}")
async def get_meeting(meeting_id: UUID, user: CurrentUser, services: ServicesDep) -> MeetingView:
    try:
        return MeetingView.of(await services.meetings.get_for(user, meeting_id))
    except MeetingNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meeting") from error
