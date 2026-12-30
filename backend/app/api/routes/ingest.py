"""The Recall ingest websocket: one connection per meeting, addressed by its secret token.

It carries either raw audio or Recall's transcripts, depending on the transcription source.
"""

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.api.deps import get_services
from app.api.ingest import INGEST_PATH
from app.ingest import IngestSupersededError

log = logging.getLogger(__name__)

router = APIRouter()

_MAX_MESSAGE_BYTES = 1_048_576
"""Recall sends audio in packets of a few kilobytes; anything larger is dropped unread."""


@router.websocket(INGEST_PATH + "/{ingest_token}")
async def recall_realtime(websocket: WebSocket, ingest_token: str) -> None:
    services = get_services(websocket)
    meeting = await services.meetings.ingest_opened(ingest_token)
    if meeting is None:
        log.warning("Refused a Recall ingest connection: unknown token or meeting over")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    try:
        async with services.ingest.connection(meeting.id) as handle:
            while True:
                message = await _receive_message(websocket)
                if len(message) > _MAX_MESSAGE_BYTES:
                    log.warning(
                        "Dropped a %d-byte Recall message for meeting %s (limit %d)",
                        len(message),
                        meeting.id,
                        _MAX_MESSAGE_BYTES,
                    )
                    continue
                await handle(message)
    except WebSocketDisconnect:
        # The meeting's status follows the Agent, not this connection, which may reconnect.
        log.info("Recall ingest for meeting %s closed", meeting.id)
    except IngestSupersededError:
        log.info("Closed an older Recall ingest connection for meeting %s", meeting.id)
        await websocket.close(code=status.WS_1000_NORMAL_CLOSURE)


async def _receive_message(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    return message.get("text") or message.get("bytes") or b""
