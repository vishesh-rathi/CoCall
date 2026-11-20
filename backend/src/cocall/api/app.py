"""FastAPI app: Panel-facing HTTP routes and websocket, auth, and the Recall ingest websocket."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from cocall.accounts import UserRepository
from cocall.api.auth import dev_router
from cocall.api.auth import router as auth_router
from cocall.api.deps import Services
from cocall.api.export import router as export_router
from cocall.api.google import GoogleSignIn
from cocall.api.google import router as google_router
from cocall.api.ingest import ingest_router, ingest_url
from cocall.api.meetings import router as meetings_router
from cocall.api.transcript import router as transcript_router
from cocall.api.transcription import Speech, StoredThenPushed, ingest_session
from cocall.config import Settings, get_settings
from cocall.db import create_engine, create_session_factory
from cocall.llm import AnthropicModel, Model
from cocall.meetings import MeetingRepository, Meetings
from cocall.recall import BotId, RecallClient, RecallTranscription
from cocall.speech import SpeechPipeline
from cocall.transcript.live import LiveTranscripts
from cocall.transcript.repository import TranscriptRepository

API_PREFIX = "/api"
SESSION_COOKIE = "cocall_session"
SESSION_MAX_AGE_S = 30 * 24 * 60 * 60
_PLACEHOLDER_SESSION_SECRET = "change-me"


class InsecureConfigurationError(RuntimeError):
    """The app was asked to run outside development with development-only settings."""


@dataclass(frozen=True, slots=True)
class _RecallBridge:
    """Sends the Agent through Recall, asking it to transcribe only when that fallback is on."""

    recall: RecallClient
    transcription: RecallTranscription | None

    async def create_bot(
        self, *, meeting_url: str, ingest_url: str, disclosure_notice: str
    ) -> BotId:
        return await self.recall.create_bot(
            meeting_url=meeting_url,
            ingest_url=ingest_url,
            disclosure_notice=disclosure_notice,
            transcription=self.transcription,
        )

    async def leave(self, bot_id: BotId) -> None:
        await self.recall.leave(bot_id)


def create_app(
    settings: Settings | None = None, *, speech: Speech | None = None, model: Model | None = None
) -> FastAPI:
    """The app; `speech` defaults to one Sarvam pipeline shared by every meeting in the process,
    and `model` to the configured Anthropic model."""
    settings = settings or get_settings()
    _refuse_insecure_settings(settings)
    transcription = RecallTranscription.from_settings(settings)
    speech = speech or SpeechPipeline.from_settings(settings)
    model = model or AnthropicModel.from_settings(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)
        transcripts = TranscriptRepository(session_factory)
        live = LiveTranscripts()
        async with RecallClient.from_settings(settings) as recall:
            app.state.services = Services(
                settings=settings,
                users=UserRepository(session_factory),
                meetings=Meetings(
                    MeetingRepository(session_factory),
                    _RecallBridge(recall, transcription),
                    ingest_url_for=partial(ingest_url, settings),
                ),
                transcripts=transcripts,
                live=live,
                ingest=ingest_session(transcription, speech, StoredThenPushed(transcripts, live)),
                model=model,
            )
            try:
                yield
            finally:
                await engine.dispose()

    app = FastAPI(title="CoCall", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret.get_secret_value(),
        session_cookie=SESSION_COOKIE,
        max_age=SESSION_MAX_AGE_S,
        same_site="lax",
        https_only=settings.app_env == "production",
    )
    app.state.google = GoogleSignIn.from_settings(settings)
    app.include_router(auth_router, prefix=API_PREFIX)
    if settings.app_env == "development":
        app.include_router(dev_router, prefix=API_PREFIX)
    app.include_router(google_router, prefix=API_PREFIX)
    app.include_router(meetings_router, prefix=API_PREFIX)
    app.include_router(transcript_router, prefix=API_PREFIX)
    app.include_router(export_router, prefix=API_PREFIX)
    app.include_router(ingest_router)
    return app


def _refuse_insecure_settings(settings: Settings) -> None:
    if settings.app_env == "development":
        return
    if settings.session_secret.get_secret_value() in ("", _PLACEHOLDER_SESSION_SECRET):
        raise InsecureConfigurationError("Set SESSION_SECRET outside development")
