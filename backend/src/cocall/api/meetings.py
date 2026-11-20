"""Panel routes for meetings: join, list, read, Delegates, delete; all ask the access policy."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from cocall.accounts import User
from cocall.api.deps import CurrentUser, ServicesDep
from cocall.meetings import (
    Meeting,
    MeetingNotFoundError,
    NotOwnerError,
    UnsupportedMeetingUrlError,
    can_manage,
)
from cocall.recall import RecallError


class JoinRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class DelegateRequest(BaseModel):
    email: str = Field(pattern=r"^\s*[^@\s]+@[^@\s]+\s*$", max_length=320)


class MeetingView(BaseModel):
    id: UUID
    platform: str
    url: str
    status: str
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    role: Literal["owner", "delegate"]
    delegates: list[str]

    @classmethod
    def of(cls, meeting: Meeting, viewer: User) -> "MeetingView":
        return cls(
            id=meeting.id,
            platform=meeting.platform.value,
            url=meeting.url,
            status=meeting.status.value,
            created_at=meeting.created_at,
            started_at=meeting.started_at,
            ended_at=meeting.ended_at,
            role="owner" if can_manage(viewer, meeting) else "delegate",
            delegates=sorted(meeting.delegate_emails),
        )


router = APIRouter(prefix="/meetings")


@router.get("")
async def list_meetings(user: CurrentUser, services: ServicesDep) -> list[MeetingView]:
    return [MeetingView.of(m, user) for m in await services.meetings.visible_to(user)]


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
    return MeetingView.of(meeting, user)


@router.get("/{meeting_id}")
async def get_meeting(meeting_id: UUID, user: CurrentUser, services: ServicesDep) -> MeetingView:
    async with _access_errors():
        return MeetingView.of(await services.meetings.get_for(user, meeting_id), user)


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meeting(meeting_id: UUID, user: CurrentUser, services: ServicesDep) -> None:
    """Permanent: the Panel asks the Owner to confirm before calling this."""
    async with _access_errors():
        try:
            await services.meetings.delete(user, meeting_id)
        except RecallError as error:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "Couldn't make CoCall leave the call; try again"
            ) from error


@router.post("/{meeting_id}/delegates")
async def add_delegate(
    meeting_id: UUID, body: DelegateRequest, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    async with _access_errors():
        meeting = await services.meetings.add_delegate(user, meeting_id, body.email)
    return MeetingView.of(meeting, user)


@router.delete("/{meeting_id}/delegates/{email}")
async def remove_delegate(
    meeting_id: UUID, email: str, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    async with _access_errors():
        meeting = await services.meetings.remove_delegate(user, meeting_id, email)
    return MeetingView.of(meeting, user)


@asynccontextmanager
async def _access_errors() -> AsyncGenerator[None]:
    try:
        yield
    except MeetingNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meeting") from error
    except NotOwnerError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the Owner can do that") from error
