"""Async client for the Recall.ai REST API, pinned to the configured region."""

import base64
from dataclasses import dataclass
from importlib.resources import files
from types import TracebackType
from typing import Any, Self

import httpx
from pydantic import BaseModel

from cocall.bridge import BotPhase
from cocall.config import Settings
from cocall.recall.errors import RecallApiError, RecallUnavailableError
from cocall.recall.transcript import RecallTranscription

type BotId = str

AGENT_NAME = "CoCall"
AUDIO_EVENT = "audio_separate_raw.data"

# Recall may add status codes without notice, so unknown codes map to UNKNOWN rather than fail.
_PHASES: dict[str, BotPhase] = {
    "ready": BotPhase.JOINING,
    "joining_call": BotPhase.JOINING,
    "in_waiting_room": BotPhase.JOINING,
    "in_call_not_recording": BotPhase.IN_CALL,
    "recording_permission_allowed": BotPhase.IN_CALL,
    "recording_permission_denied": BotPhase.IN_CALL,
    "in_call_recording": BotPhase.IN_CALL,
    "call_ended": BotPhase.LEFT,
    "done": BotPhase.LEFT,
    "analysis_done": BotPhase.LEFT,
    "analysis_failed": BotPhase.LEFT,
    "media_expired": BotPhase.LEFT,
    "fatal": BotPhase.FAILED,
}


@dataclass(frozen=True, slots=True)
class BotStatus:
    code: str
    sub_code: str | None

    @property
    def phase(self) -> BotPhase:
        return _PHASES.get(self.code, BotPhase.UNKNOWN)


_JOINING = BotStatus(code="joining_call", sub_code=None)

_TRANSCRIBING_IMAGE = {
    "kind": "jpeg",
    "b64_data": base64.b64encode(
        files("cocall.recall").joinpath("assets/transcribing.jpg").read_bytes()
    ).decode("ascii"),
}


class _StatusChange(BaseModel):
    code: str
    sub_code: str | None


class _Bot(BaseModel):
    id: str
    status_changes: list[_StatusChange]


class RecallClient:
    """Sends the Agent through Recall. With `transcription`, Recall transcribes each meeting and
    streams transcripts instead of raw audio."""

    def __init__(
        self, http: httpx.AsyncClient, transcription: RecallTranscription | None = None
    ) -> None:
        self._http = http
        self._transcription = transcription

    @classmethod
    def from_settings(
        cls, settings: Settings, transcription: RecallTranscription | None = None
    ) -> Self:
        http = httpx.AsyncClient(
            base_url=settings.recall_region_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Token {settings.recall_api_key.get_secret_value()}"},
            timeout=30.0,
        )
        return cls(http, transcription)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._http.aclose()

    async def create_bot(
        self,
        *,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
    ) -> BotId:
        """Send the Agent into a meeting, streaming each participant's audio to the ingest URL.

        On joining it posts the Disclosure Notice in chat and shows "Transcribing" on camera.
        """
        body: dict[str, Any] = {
            "meeting_url": meeting_url,
            "bot_name": AGENT_NAME,
            # Meet and Teams accept only "everyone"; Zoom also offers host-only, which we never want
            "chat": {"on_bot_join": {"send_to": "everyone", "message": disclosure_notice}},
            "automatic_video_output": {
                "in_call_recording": _TRANSCRIBING_IMAGE,
                "in_call_not_recording": _TRANSCRIBING_IMAGE,
            },
            "recording_config": {
                **_media_config(self._transcription),
                # Zero Data Retention: Recall stores no recording media (issue 01).
                "retention": None,
                "realtime_endpoints": [
                    {
                        "type": "websocket",
                        "url": ingest_url,
                        "events": _realtime_events(self._transcription),
                    }
                ],
            },
        }
        bot = await self._bot_request("POST", "bot/", json=body)
        return bot.id

    async def bot_status(self, bot_id: BotId) -> BotStatus:
        bot = await self._bot_request("GET", f"bot/{bot_id}/")
        if not bot.status_changes:
            return _JOINING
        latest = bot.status_changes[-1]
        return BotStatus(code=latest.code, sub_code=latest.sub_code)

    async def bot_phase(self, bot_id: BotId) -> BotPhase:
        return (await self.bot_status(bot_id)).phase

    async def leave(self, bot_id: BotId) -> None:
        await self._request("POST", f"bot/{bot_id}/leave_call/")

    async def send_chat_message(self, bot_id: BotId, message: str) -> None:
        body = {"to": "everyone", "message": message}
        await self._request("POST", f"bot/{bot_id}/send_chat_message/", json=body)

    async def _bot_request(self, method: str, path: str, json: Any = None) -> _Bot:
        response = await self._request(method, path, json=json)
        return _Bot.model_validate_json(response.content)

    async def _request(self, method: str, path: str, json: Any = None) -> httpx.Response:
        try:
            response = await self._http.request(method, path, json=json)
        except httpx.TransportError as error:
            raise RecallUnavailableError(str(error)) from error
        if response.is_error:
            raise RecallApiError(response.status_code, response.text)
        return response


def _media_config(transcription: RecallTranscription | None) -> dict[str, Any]:
    if transcription is None:
        return {"audio_separate_raw": {}}
    return transcription.recording_config()


def _realtime_events(transcription: RecallTranscription | None) -> list[str]:
    if transcription is None:
        return [AUDIO_EVENT]
    return transcription.realtime_events
