"""Async client for the Recall.ai REST API, pinned to the configured region."""

import base64
from datetime import datetime
from functools import cache
from http import HTTPStatus
from importlib.resources import files
from types import TracebackType
from typing import Any, Self

import httpx
from pydantic import BaseModel, ValidationError

from app.bridge import BotPhase, BotStatus, BotTrouble
from app.core.config import Settings
from app.core.logs import shape_of
from app.recall.chat import CHAT_EVENT
from app.recall.errors import (
    RecallApiError,
    RecallPayloadError,
    RecallRefusedError,
    RecallUnavailableError,
)
from app.recall.transcript import RecallTranscription
from app.transcript.model import MeetingId

type BotId = str

AGENT_NAME = "CoCall"
AUDIO_EVENT = "audio_separate_raw.data"
_VOICE_BOT_VARIANT = "web_4_core"
_RECALL_PLATFORMS = ("zoom", "google_meet", "microsoft_teams")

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

# Only what the Owner can understand and act on; Recall adds sub codes without notice, and any
# other reads as no particular trouble.
_TROUBLES: dict[str, BotTrouble] = {
    "bot_kicked_from_waiting_room": BotTrouble.REFUSED,
    "bot_kicked_from_call": BotTrouble.REFUSED,
    "timeout_exceeded_waiting_room": BotTrouble.NOT_ADMITTED,
    "call_ended_by_platform_waiting_room_timeout": BotTrouble.NOT_ADMITTED,
    "meeting_not_started": BotTrouble.NOT_STARTED,
    "microsoft_teams_event_not_started_for_external": BotTrouble.NOT_STARTED,
    "call_ended_by_host": BotTrouble.ALREADY_OVER,
    "meeting_ended": BotTrouble.ALREADY_OVER,
    "meeting_not_found": BotTrouble.BAD_LINK,
    "meeting_link_expired": BotTrouble.BAD_LINK,
    "meeting_link_invalid": BotTrouble.BAD_LINK,
    "meeting_password_incorrect": BotTrouble.WRONG_PASSCODE,
    "meeting_requires_registration": BotTrouble.SIGN_IN_NEEDED,
    "meeting_requires_sign_in": BotTrouble.SIGN_IN_NEEDED,
    "zoom_registration_required": BotTrouble.SIGN_IN_NEEDED,
    "zoom_sso_login_required": BotTrouble.SIGN_IN_NEEDED,
    "zoom_anonymous_join_not_allowed": BotTrouble.SIGN_IN_NEEDED,
    "zoom_authorized_participants_only": BotTrouble.SIGN_IN_NEEDED,
    "google_meet_organisation_restricted": BotTrouble.SIGN_IN_NEEDED,
    "microsoft_teams_sign_in_credentials_missing": BotTrouble.SIGN_IN_NEEDED,
    "microsoft_teams_bot_not_invited": BotTrouble.SIGN_IN_NEEDED,
    "meeting_locked": BotTrouble.LOCKED_OR_FULL,
    "meeting_full": BotTrouble.LOCKED_OR_FULL,
    "meeting_not_accessible": BotTrouble.BLOCKED,
    "zoom_bot_blocked": BotTrouble.BLOCKED,
    "zoom_web_disallowed": BotTrouble.BLOCKED,
    "zoom_captcha_required": BotTrouble.BLOCKED,
    "google_meet_bot_blocked": BotTrouble.BLOCKED,
    "google_meet_knocking_disabled": BotTrouble.BLOCKED,
    "microsoft_teams_captcha_error": BotTrouble.BLOCKED,
}
_MEETING_KEY = "meeting_id"
"""The bot's metadata naming our meeting, so a bot whose creation went unanswered can be found."""


@cache
def _transcribing_image() -> dict[str, str]:
    jpeg = files("app.recall").joinpath("assets/transcribing.jpg").read_bytes()
    return {"kind": "jpeg", "b64_data": base64.b64encode(jpeg).decode("ascii")}


class _StatusChange(BaseModel):
    code: str
    sub_code: str | None = None
    created_at: datetime | None = None


class _Bot(BaseModel):
    id: str
    status_changes: list[_StatusChange]


class _FoundBot(BaseModel):
    id: str
    metadata: dict[str, object] | None = None


class _FoundBots(BaseModel):
    results: list[_FoundBot]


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
            base_url=settings.recall_region_base_url + "/",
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
        meeting_id: MeetingId,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
        voice_page_url: str | None = None,
    ) -> BotId:
        """Send the Agent into a meeting, streaming each participant's audio to the ingest URL.

        On joining it posts the Disclosure Notice in chat and shows "Transcribing" on camera.
        With `voice_page_url`, its camera and microphone are that page (ADR 0015), which draws
        the tile itself and plays what the Agent says. Raises RecallRefusedError if Recall
        answered without creating one.
        """
        body: dict[str, Any] = {
            "meeting_url": meeting_url,
            "bot_name": AGENT_NAME,
            "metadata": {_MEETING_KEY: str(meeting_id)},
            # Meet and Teams accept only "everyone"; Zoom also offers host-only, which we never want
            "chat": {"on_bot_join": {"send_to": "everyone", "message": disclosure_notice}},
            **_camera(voice_page_url),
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
        try:
            bot = await self._bot_request("POST", "bot/", json=body)
        except RecallApiError as error:
            # 507: none free. Any other 5xx may come from a gateway, after the bot was created.
            if error.status_code < 500 or error.status_code == HTTPStatus.INSUFFICIENT_STORAGE:
                raise RecallRefusedError(error.status_code, error.body) from error
            raise
        return bot.id

    async def bot_sent_for(self, meeting_id: MeetingId) -> BotId | None:
        """The bot `create_bot` created for the meeting, found by its metadata."""
        response = await self._request(
            "GET", "bot/", params={f"metadata__{_MEETING_KEY}": str(meeting_id)}
        )
        # Checked here too: were the filter ignored, another meeting's bot would be recalled.
        return next(
            (
                bot.id
                for bot in _read(_FoundBots, response).results
                if (bot.metadata or {}).get(_MEETING_KEY) == str(meeting_id)
            ),
            None,
        )

    async def bot_phase(self, bot_id: BotId) -> BotStatus:
        """What the bot is doing now, from its latest status change (none yet means joining),
        and since when: the first change into that phase ("call_ended", not the later "done" or
        "media_expired")."""
        bot = await self._bot_request("GET", f"bot/{bot_id}/")
        if not bot.status_changes:
            return BotStatus(BotPhase.JOINING)
        phase = phase_of(bot.status_changes[-1].code)
        since = next(c.created_at for c in bot.status_changes if phase_of(c.code) is phase)
        trouble = next(
            (
                _TROUBLES[c.sub_code]
                for c in bot.status_changes
                if phase_of(c.code) is phase and c.sub_code in _TROUBLES
            ),
            None,
        )
        return BotStatus(phase, since, trouble)

    async def leave(self, bot_id: BotId) -> None:
        await self._request("POST", f"bot/{bot_id}/leave_call/")

    async def send_chat(self, bot_id: BotId, message: str) -> None:
        """Post in the meeting's chat, to everyone (the only recipient Meet and Teams allow)."""
        body = {"to": "everyone", "message": message}
        await self._request("POST", f"bot/{bot_id}/send_chat_message/", json=body)

    async def _bot_request(self, method: str, path: str, json: Any = None) -> _Bot:
        response = await self._request(method, path, json=json)
        return _read(_Bot, response)

    async def _request(
        self, method: str, path: str, json: Any = None, params: dict[str, str] | None = None
    ) -> httpx.Response:
        try:
            response = await self._http.request(method, path, json=json, params=params)
        except httpx.TransportError as error:
            raise RecallUnavailableError(str(error)) from error
        if response.is_error:
            raise RecallApiError(response.status_code, response.text)
        return response


def _read[Model: BaseModel](model: type[Model], response: httpx.Response) -> Model:
    try:
        return model.model_validate_json(response.content)
    except ValidationError as error:
        raise RecallPayloadError(f"Unrecognised Recall response: {shape_of(error)}") from None


def phase_of(status_code: str) -> BotPhase:
    return _PHASES.get(status_code, BotPhase.UNKNOWN)


def _camera(voice_page_url: str | None) -> dict[str, Any]:
    """The static "Transcribing" tile, or our voice page on a bot big enough to run it.

    Recall refuses `automatic_video_output` beside an Output Media camera, and its default bot
    plays a page's audio choppily (Recall's FAQ), so a voice bot is `web_4_core`.
    """
    if voice_page_url is None:
        return {
            "automatic_video_output": {
                "in_call_recording": _transcribing_image(),
                "in_call_not_recording": _transcribing_image(),
            }
        }
    return {
        "output_media": {"camera": {"kind": "webpage", "config": {"url": voice_page_url}}},
        "variant": {platform: _VOICE_BOT_VARIANT for platform in _RECALL_PLATFORMS},
    }


def _media_config(transcription: RecallTranscription | None) -> dict[str, Any]:
    if transcription is None:
        return {"audio_separate_raw": {}}
    return transcription.recording_config()


def _realtime_events(transcription: RecallTranscription | None) -> list[str]:
    """What the ingest websocket carries: speech one way or the other, and chat for Invocations."""
    if transcription is None:
        return [AUDIO_EVENT, CHAT_EVENT]
    return [*transcription.realtime_events, CHAT_EVENT]
