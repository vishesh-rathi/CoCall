"""Frontend routes for a meeting's Materials: list, upload, open, share or keep Internal, delete to
the Trash or for good, and restore.

Only the Owner and Delegates reach them (`Meetings.get_for`); Materials are never shown to others.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.api.deps import CurrentUser, ServicesDep, VisibleMeeting
from app.api.errors import too_large, too_many, wait_for
from app.core.audit import TRASH_RETENTION
from app.materials import (
    IndexState,
    KnowledgeBaseError,
    Material,
    MaterialNotFoundError,
    Sharing,
    TooManyUploadsError,
    UnreadableMaterialError,
    retryable,
)


class MaterialView(BaseModel):
    id: UUID
    filename: str
    sharing: Sharing
    state: IndexState
    failure: str | None
    retryable: bool
    """Whether "Try again" (setting the same sharing) may mend a failed Material."""
    uploaded_by: str
    uploaded_at: datetime
    purge_at: datetime | None
    """When a Material in the Trash is purged for good."""
    screened: bool
    """Screened for instructions aimed at CoCall: until then, meeting answers leave it out."""
    left_out: list[str]
    """Where the screen found such instructions ("page 3"; "" for a file indexed whole): no
    answer draws on those places."""

    @classmethod
    def of(cls, material: Material) -> "MaterialView":
        return cls(
            id=material.id,
            filename=material.filename,
            sharing=material.sharing,
            state=material.state,
            failure=material.failure,
            retryable=retryable(material),
            uploaded_by=material.uploaded_by,
            uploaded_at=material.uploaded_at,
            purge_at=material.deleted_at and material.deleted_at + TRASH_RETENTION,
            screened=material.screened,
            left_out=list(material.left_out),
        )


class SharingRequest(BaseModel):
    sharing: Sharing


router = APIRouter(prefix="/meetings")


@asynccontextmanager
async def _material_errors() -> AsyncGenerator[None]:
    try:
        yield
    except MaterialNotFoundError as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "This file couldn't be found. It may have been deleted."
        ) from error
    except KnowledgeBaseError as error:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "CoCall couldn't reach its file storage just now. Please try again in a minute.",
        ) from error


@router.get("/{meeting_id}/materials")
async def list_materials(meeting: VisibleMeeting, services: ServicesDep) -> list[MaterialView]:
    return [MaterialView.of(m) for m in await services.materials.of_meeting(meeting.id)]


@router.get("/{meeting_id}/materials/trash")
async def list_trashed_materials(
    meeting: VisibleMeeting, services: ServicesDep
) -> list[MaterialView]:
    return [MaterialView.of(m) for m in await services.materials.trashed(meeting.id)]


@router.post("/{meeting_id}/materials", status_code=status.HTTP_201_CREATED)
async def upload_material(
    meeting: VisibleMeeting,
    file: Annotated[UploadFile, File()],
    user: CurrentUser,
    services: ServicesDep,
) -> MaterialView:
    max_bytes = services.materials.limits.max_upload_bytes
    try:
        # The body waits on disk until its turn.
        async with services.materials.turn_to_upload(meeting.id):
            content = await file.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, too_large(max_bytes))
            material = await services.materials.upload(
                meeting.id,
                filename=(file.filename or "material.txt")[-255:],
                content=content,
                uploaded_by=user.email,
            )
    except UnreadableMaterialError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except TooManyUploadsError as error:
        raise too_many(
            error,
            "You've uploaded a lot of files this hour. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    services.panel_changes.publish(meeting.id, "materials_changed")
    return MaterialView.of(material)


@router.get("/{meeting_id}/materials/{material_id}/file")
async def open_material(
    meeting: VisibleMeeting, material_id: UUID, services: ServicesDep
) -> RedirectResponse:
    """The uploaded file, through a short-lived link; a `#page=N` fragment survives the redirect."""
    async with _material_errors():
        url = await services.materials.original_url(meeting.id, material_id)
    return RedirectResponse(url, status.HTTP_307_TEMPORARY_REDIRECT)


@router.patch("/{meeting_id}/materials/{material_id}")
async def set_sharing(
    meeting: VisibleMeeting,
    material_id: UUID,
    body: SharingRequest,
    services: ServicesDep,
) -> MaterialView:
    async with _material_errors():
        material = await services.materials.set_sharing(meeting.id, material_id, body.sharing)
    services.panel_changes.publish(meeting.id, "materials_changed")
    return MaterialView.of(material)


@router.delete("/{meeting_id}/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_material(
    meeting: VisibleMeeting,
    material_id: UUID,
    user: CurrentUser,
    services: ServicesDep,
    permanently: bool = False,
) -> None:
    """To the Trash, or purged at once `permanently` (one already in the Trash too)."""
    async with _material_errors():
        await services.materials.delete(
            meeting.id, material_id, by=user.email, permanently=permanently
        )
    services.panel_changes.publish(meeting.id, "materials_changed")


@router.post("/{meeting_id}/materials/{material_id}/restore")
async def restore_material(
    meeting: VisibleMeeting, material_id: UUID, services: ServicesDep
) -> MaterialView:
    async with _material_errors():
        material = await services.materials.restore(meeting.id, material_id)
    services.panel_changes.publish(meeting.id, "materials_changed")
    return MaterialView.of(material)
