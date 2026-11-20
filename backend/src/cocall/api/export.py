"""Panel route for downloading a meeting's Clean Export, for the Owner and Delegates only."""

from enum import StrEnum
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Response, status

from cocall.api.deps import CurrentUser, ServicesDep
from cocall.export import CleanExport, clean_export, to_docx, to_markdown
from cocall.llm import ModelError
from cocall.meetings import Meeting, MeetingNotFoundError

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class ExportFormat(StrEnum):
    MARKDOWN = "markdown"
    DOCX = "docx"


router = APIRouter(prefix="/meetings")


@router.get("/{meeting_id}/export")
async def download_clean_export(
    meeting_id: UUID,
    user: CurrentUser,
    services: ServicesDep,
    format: ExportFormat = ExportFormat.MARKDOWN,
    translation: bool = False,
) -> Response:
    try:
        meeting = await services.meetings.get_for(user, meeting_id)
    except MeetingNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meeting") from error
    transcript = await services.transcripts.transcript(meeting.id)
    try:
        export = await clean_export(transcript, services.model, include_translation=translation)
    except ModelError as error:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The Clean Export could not be produced; try again"
        ) from error
    return await _download(meeting, export, format)


async def _download(meeting: Meeting, export: CleanExport, format: ExportFormat) -> Response:
    name = f"cocall-{meeting.created_at:%Y-%m-%d}-{meeting.id.hex[:8]}"
    if format is ExportFormat.DOCX:
        content = await anyio.to_thread.run_sync(to_docx, export)
        return _attachment(content, DOCX_MEDIA_TYPE, f"{name}.docx")
    return _attachment(to_markdown(export).encode(), "text/markdown; charset=utf-8", f"{name}.md")


def _attachment(content: bytes, media_type: str, filename: str) -> Response:
    headers = {"content-disposition": f'attachment; filename="{filename}"'}
    return Response(content, media_type=media_type, headers=headers)
