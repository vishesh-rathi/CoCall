"""FastAPI app: the Recall ingest websocket (L1 tracer)."""

import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from cocall.config import Settings
from cocall.recall import RecallPayloadError, parse_audio_packet
from cocall.speech.model import AudioChunk

type AudioChunkHandler = Callable[[AudioChunk], Awaitable[None]]

RECALL_AUDIO_PATH = "/recall/audio"

logger = logging.getLogger(__name__)


async def log_audio_chunk(chunk: AudioChunk) -> None:
    logger.info(
        "audio from %s at %s: %d bytes",
        chunk.participant.name,
        chunk.captured_at.isoformat(),
        len(chunk.pcm),
    )


def audio_ingest_url(settings: Settings) -> str:
    """The address Recall streams audio to, derived from the public base URL."""
    base = settings.public_base_url.rstrip("/")
    websocket_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return websocket_base + RECALL_AUDIO_PATH


def create_app(on_audio: AudioChunkHandler = log_audio_chunk) -> FastAPI:
    app = FastAPI(title="CoCall")

    @app.websocket(RECALL_AUDIO_PATH)
    async def recall_audio(websocket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        await websocket.accept()
        try:
            while True:
                await _handle_message(await _receive_message(websocket), on_audio)
        except WebSocketDisconnect:
            logger.info("Recall audio stream closed")

    return app


async def _receive_message(websocket: WebSocket) -> str | bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    return message.get("text") or message.get("bytes") or b""


async def _handle_message(message: str | bytes, on_audio: AudioChunkHandler) -> None:
    try:
        chunk = parse_audio_packet(message)
    except RecallPayloadError:
        # One bad packet shouldn't end the meeting's audio stream.
        logger.exception("Dropped an unrecognised Recall audio packet")
        return
    await on_audio(chunk)
