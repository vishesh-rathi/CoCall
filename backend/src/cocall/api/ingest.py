"""The Recall ingest websocket: one connection per meeting, addressed by its secret token.

It carries either raw audio or Recall's transcripts, depending on the transcription source.
"""

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from cocall.api.deps import get_services
from cocall.config import Settings

INGEST_PATH = "/recall/realtime"

logger = logging.getLogger(__name__)


def ingest_url(settings: Settings, ingest_token: str) -> str:
    """The address Recall streams one meeting's realtime events to, from the public base URL."""
    base = settings.public_base_url.rstrip("/")
    websocket_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{websocket_base}{INGEST_PATH}/{ingest_token}"


ingest_router = APIRouter()


@ingest_router.websocket(INGEST_PATH + "/{ingest_token}")
async def recall_realtime(websocket: WebSocket, ingest_token: str) -> None:
    services = get_services(websocket)
    meeting = await services.meetings.ingest_opened(ingest_token)
    if meeting is None:
        logger.warning("Refused a Recall ingest connection: unknown token or meeting over")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    try:
        async with services.ingest(meeting.id) as handle:
            while True:
                await handle(await _receive_message(websocket))
    except WebSocketDisconnect:
        # The meeting's status follows the Agent, not this connection, which may reconnect.
        logger.info("Recall ingest for meeting %s closed", meeting.id)


async def _receive_message(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    return message.get("text") or message.get("bytes") or b""
