"""The Recall ingest websocket: one connection per meeting, addressed by its secret token."""

import logging
from collections.abc import Awaitable, Callable

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from cocall.api.deps import get_services
from cocall.config import Settings
from cocall.recall import RecallPayloadError, parse_audio_packet
from cocall.speech.model import AudioChunk
from cocall.transcript.model import MeetingId

type AudioChunkHandler = Callable[[MeetingId, AudioChunk], Awaitable[None]]

RECALL_AUDIO_PATH = "/recall/audio"

logger = logging.getLogger(__name__)


async def log_audio_chunk(meeting_id: MeetingId, chunk: AudioChunk) -> None:
    logger.info(
        "meeting %s: audio from %s at %s: %d bytes",
        meeting_id,
        chunk.participant.name,
        chunk.captured_at.isoformat(),
        len(chunk.pcm),
    )


def audio_ingest_url(settings: Settings, ingest_token: str) -> str:
    """The address Recall streams one meeting's audio to, derived from the public base URL."""
    base = settings.public_base_url.rstrip("/")
    websocket_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return f"{websocket_base}{RECALL_AUDIO_PATH}/{ingest_token}"


def ingest_router(on_audio: AudioChunkHandler) -> APIRouter:
    router = APIRouter()

    @router.websocket(RECALL_AUDIO_PATH + "/{ingest_token}")
    async def recall_audio(  # pyright: ignore[reportUnusedFunction]
        websocket: WebSocket, ingest_token: str
    ) -> None:
        meetings = get_services(websocket).meetings
        meeting = await meetings.audio_stream_opened(ingest_token)
        if meeting is None:
            logger.warning("Refused a Recall audio stream with an unknown token")
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await websocket.accept()
        try:
            while True:
                await _handle_message(meeting.id, await _receive_message(websocket), on_audio)
        except WebSocketDisconnect:
            logger.info("Recall audio stream for meeting %s closed", meeting.id)
        finally:
            # Even a cancelled connection (server shutdown) must not leave the meeting in call.
            with anyio.CancelScope(shield=True):
                await meetings.audio_stream_closed(meeting.id)

    return router


async def _receive_message(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    return message.get("text") or message.get("bytes") or b""


async def _handle_message(
    meeting_id: MeetingId, message: str | bytes, on_audio: AudioChunkHandler
) -> None:
    try:
        chunk = parse_audio_packet(message)
    except RecallPayloadError:
        # One bad packet shouldn't end the meeting's audio stream.
        logger.exception("Dropped an unrecognised Recall audio packet")
        return
    await on_audio(meeting_id, chunk)
