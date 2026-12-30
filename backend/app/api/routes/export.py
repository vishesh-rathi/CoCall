"""Frontend route to download a meeting's Transcript as a document, for the Owner and Delegates."""

import logging
from datetime import UTC, datetime
from typing import Annotated

import anyio
from fastapi import APIRouter, HTTPException, Query, Response, status

from app.api.deps import Services, ServicesDep, VisibleMeeting
from app.api.errors import too_many, wait_for
from app.export import (
    ExportFile,
    ExportFormat,
    ExportOptions,
    MeetingDetails,
    TooManyExportsError,
    export_file,
    file_name,
)
from app.llm import ModelError
from app.meetings import Meeting
from app.transcript.model import Script

log = logging.getLogger(__name__)

router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/export")
async def download_export(
    meeting: VisibleMeeting,
    services: ServicesDep,
    export_format: Annotated[ExportFormat, Query(alias="format")] = ExportFormat.PDF,
    script: Annotated[tuple[Script, ...], Query()] = (Script.NATIVE,),
    translation: bool = False,
) -> Response:
    transcript = await services.transcripts.transcript(meeting.id)
    # One section per script chosen, native first, however the query listed them.
    options = ExportOptions(tuple(s for s in Script if s in script), translation)
    try:
        export = await services.exports.prepare(
            meeting.id,
            transcript,
            await _details(services, meeting),
            options,
            exported_at=datetime.now(UTC),
        )
    except TooManyExportsError as error:
        raise too_many(
            error,
            "Several exports of this meeting were just prepared. "
            f"Please try again {wait_for(error.retry_after_s)}.",
        ) from error
    except ModelError as error:
        log.warning("Export of meeting %s failed: %s", meeting.id, error)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "CoCall couldn't prepare the download just now. Please try again.",
        ) from error
    name = file_name(meeting.id, meeting.created_at)
    return _attachment(await anyio.to_thread.run_sync(export_file, export, export_format, name))


async def _details(services: Services, meeting: Meeting) -> MeetingDetails:
    owner = await services.users.get(meeting.owner_id)
    assert owner is not None, "meetings.owner_id is a foreign key to users"
    return MeetingDetails(
        platform=meeting.platform.label,
        url=meeting.url,
        owner=owner.name,
        started_at=meeting.started_at,
        ended_at=meeting.ended_at,
    )


def _attachment(file: ExportFile) -> Response:
    headers = {"content-disposition": f'attachment; filename="{file.filename}"'}
    return Response(file.content, media_type=file.media_type, headers=headers)
