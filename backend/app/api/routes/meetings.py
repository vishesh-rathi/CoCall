"""Frontend routes for meetings: join, list, read, Delegates, web checks, delete to the Trash or
for good, and the Owner's Trash; all ask the access policy."""

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, status
from pydantic import BaseModel

from app.accounts import User
from app.api.deps import (
    CurrentUser,
    Services,
    ServicesDep,
    VisibleMeeting,
)
from app.api.errors import too_many, wait_for
from app.api.ingest import redacted
from app.api.inputs import ClientName, EmailAddress, MeetingUrl
from app.artifacts import ArtifactFileError
from app.bridge import AgentNotSentError, BridgeError
from app.core.audit import TRASH_RETENTION
from app.materials import KnowledgeBaseError
from app.meetings import (
    Meeting,
    MeetingStatus,
    NotACallLinkError,
    Platform,
    Role,
    TooManyActiveMeetingsError,
    TooManyJoinsError,
    UnsupportedMeetingUrlError,
    role_of,
)


class JoinRequest(BaseModel):
    url: MeetingUrl
    voice: bool = True
    """Whether anyone in the call may ask the Agent aloud (ADR 0015)."""
    client_name: ClientName | None = None
    """The company the call is with, so no web search carries its name."""


class DelegateRequest(BaseModel):
    email: EmailAddress


class SettingsRequest(BaseModel):
    """Only the settings sent change."""

    web_checks: bool | None = None
    client_name: ClientName | None = None
    """Empty or null names no client."""


class OwnersSideRequest(BaseModel):
    on: bool


class MeetingView(BaseModel):
    id: UUID
    platform: Platform
    url: str
    status: MeetingStatus
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    role: Role
    delegates: list[str]
    web_checks: bool
    voice: bool
    client_name: str | None
    owners_side: list[str]
    """Participant keys marked as speaking for the Owner."""
    hearing: bool
    """False once the Agent, though in the call, will hear nothing more of it: its connection to
    CoCall was lost for longer than it is retried."""
    failure_reason: str | None
    """Why the Agent never got in, or dropped out, in one plain sentence; only when failed."""
    purge_at: datetime | None
    """When a meeting in the Trash is purged for good."""

    @classmethod
    def of(cls, meeting: Meeting, viewer: User, *, hearing: bool) -> "MeetingView":
        role = role_of(viewer, meeting)
        if role is None:
            raise ValueError("Only the Owner and Delegates see a meeting")
        return cls(
            id=meeting.id,
            platform=meeting.platform,
            url=meeting.url,
            status=meeting.status,
            created_at=meeting.created_at,
            started_at=meeting.started_at,
            ended_at=meeting.ended_at,
            role=role,
            delegates=sorted(meeting.delegate_emails),
            web_checks=meeting.web_checks,
            voice=meeting.voice,
            client_name=meeting.client_name,
            owners_side=sorted(meeting.owners_side),
            hearing=hearing,
            failure_reason=meeting.failure_reason,
            purge_at=meeting.deleted_at and meeting.deleted_at + TRASH_RETENTION,
        )


log = logging.getLogger(__name__)

router = APIRouter(prefix="/meetings")


def _view(meeting: Meeting, viewer: User, services: Services) -> MeetingView:
    return MeetingView.of(meeting, viewer, hearing=services.meetings.is_hearing(meeting))


@router.get("")
async def list_meetings(user: CurrentUser, services: ServicesDep) -> list[MeetingView]:
    return [_view(m, user, services) for m in await services.meetings.visible_to(user)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def join_meeting(body: JoinRequest, user: CurrentUser, services: ServicesDep) -> MeetingView:
    try:
        meeting = await services.meetings.join(
            user, body.url, voice=body.voice, client_name=body.client_name
        )
    except NotACallLinkError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"That {error.platform.label} link doesn't lead to a meeting. Copy the full meeting "
            "link from your invite and try again.",
        ) from error
    except UnsupportedMeetingUrlError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That isn't a Google Meet, Zoom or Teams meeting link. Copy the link from your "
            "meeting invite and try again.",
        ) from error
    except TooManyActiveMeetingsError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"CoCall is already in {error.limit} of your meetings, the most it can be in at once. "
            "You can join this one when one of those calls ends, or after you remove CoCall "
            "from one of them or delete it.",
        ) from error
    except TooManyJoinsError as error:
        raise too_many(
            error,
            "You've sent CoCall to a lot of meetings this hour. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    except BridgeError as error:
        log.warning("Couldn't send the Agent to a meeting: %s", redacted(str(error)))
        if isinstance(error, AgentNotSentError) and error.bad_link:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "CoCall couldn't use that meeting link. Check that it's the full link from your "
                "invite and try again.",
            ) from error
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "CoCall couldn't join that meeting just now. Please try again in a minute.",
        ) from error
    return _view(meeting, user, services)


@router.get("/trash")
async def list_trash(user: CurrentUser, services: ServicesDep) -> list[MeetingView]:
    """The meetings the signed-in Owner deleted that are still restorable."""
    return [_view(m, user, services) for m in await services.meetings.trashed(user)]


@router.post("/trash/{trashed_id}/restore")
async def restore_meeting(
    trashed_id: UUID, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    meeting = await services.meetings.restore(user, trashed_id)
    return _view(meeting, user, services)


@router.get("/{meeting_id}")
async def get_meeting(
    meeting: VisibleMeeting, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    return _view(meeting, user, services)


@router.patch("/{meeting_id}")
async def change_settings(
    meeting_id: UUID, body: SettingsRequest, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    meeting = await services.meetings.get_for(user, meeting_id)
    if body.web_checks is not None:
        meeting = await services.meetings.set_web_checks(user, meeting_id, body.web_checks)
    if "client_name" in body.model_fields_set:
        meeting = await services.meetings.set_client_name(user, meeting_id, body.client_name)
    return _view(meeting, user, services)


@router.put("/{meeting_id}/owners-side/{participant_key}")
async def mark_owners_side(
    meeting_id: UUID,
    participant_key: Annotated[str, Path(min_length=1, max_length=128)],
    body: OwnersSideRequest,
    user: CurrentUser,
    services: ServicesDep,
) -> MeetingView:
    """Mark a participant as speaking for the Owner, or unmark them; the next answer for the
    meeting follows it."""
    meeting = await services.meetings.set_on_owners_side(user, meeting_id, participant_key, body.on)
    return _view(meeting, user, services)


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meeting(
    meeting_id: UUID, user: CurrentUser, services: ServicesDep, permanently: bool = False
) -> None:
    """To the Owner's Trash, or purged at once `permanently` (one already in the Trash too);
    the frontend asks the Owner to confirm either way, more strongly for the second."""
    try:
        await services.meetings.delete(user, meeting_id, permanently=permanently)
    except BridgeError as error:
        log.warning(
            "Couldn't take the Agent out of meeting %s: %s", meeting_id, redacted(str(error))
        )
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "CoCall couldn't leave the call just now. Please try again.",
        ) from error
    except (KnowledgeBaseError, ArtifactFileError) as error:
        log.warning("Couldn't erase the files of meeting %s: %s", meeting_id, error)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "CoCall couldn't delete this meeting's files just now, so the meeting is in the "
            "Trash. Please delete it from there in a minute.",
        ) from error


@router.post("/{meeting_id}/delegates")
async def add_delegate(
    meeting_id: UUID, body: DelegateRequest, user: CurrentUser, services: ServicesDep
) -> MeetingView:
    meeting = await services.meetings.add_delegate(user, meeting_id, body.email)
    return _view(meeting, user, services)


@router.delete("/{meeting_id}/delegates/{email}")
async def remove_delegate(
    meeting_id: UUID,
    email: Annotated[EmailAddress, Path()],
    user: CurrentUser,
    services: ServicesDep,
) -> MeetingView:
    meeting = await services.meetings.remove_delegate(user, meeting_id, email)
    return _view(meeting, user, services)
