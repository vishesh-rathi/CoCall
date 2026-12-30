"""The FastAPI app: composes the services and mounts the frontend-facing routes and the Recall
ingest websocket. `serve` is what uvicorn runs; tests build the app with `create_app`."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from uuid import UUID

import anyio
import anyio.abc
import anyio.to_thread
import httpx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app import privacy, providers
from app.accounts import UserRepository
from app.answers import Answers, AskRepository, Asks, Moderation, WebLookup
from app.api import routes
from app.api.deps import PanelEvent, Services, signed_in
from app.api.errors import invalid_request, meeting_not_found, owner_only, unexpected
from app.api.ingest import ingest_url, redact_tokens_in_server_logs, voice_page_url
from app.api.upload_limit import UploadSizeLimit
from app.artifacts import (
    DEFAULT_ARTIFACT_LIMITS,
    MAX_OUTLINE_BYTES,
    MAX_THEME_BYTES,
    ArtifactFiles,
    ArtifactLimits,
    ArtifactRepository,
    Artifacts,
    ArtifactWriter,
    DeckDrafter,
    DeckThemes,
    DocumentDrafter,
    DraftingWriter,
    SheetDrafter,
    SourceGatherer,
    Templates,
    ThemeRepository,
)
from app.bridge import BridgeMessages
from app.core import tracing
from app.core.audit import PURGE_INTERVAL_S
from app.core.background import in_background
from app.core.config import Settings, get_settings
from app.core.connections import KEEP_CONNECTIONS_S
from app.core.db import (
    MeetingGoneError,
    SessionFactory,
    create_engine,
    create_session_factory,
    the_only_backend,
)
from app.core.identity import Authenticator
from app.core.lifetimes import MeetingLifetimes
from app.core.logs import configure_logging
from app.core.loop_lag import sample_loop_lag
from app.core.meeting_lookups import MeetingName
from app.core.rate_limit import RateLimiter
from app.core.web import WebSearch
from app.export import ExportLimits, Exports
from app.ingest import MeetingIngest, Recorder, Speech
from app.invocations import ChatInvocations, InvocationLimits, InvocationRates
from app.llm import (
    DecisionModel,
    Gateway,
    InjectionScreen,
    Langfuse,
    LangfuseTracer,
    Model,
    Role,
    StreamingModel,
    langfuse_from_settings,
)
from app.materials import (
    INDEXING_POLL_INTERVAL_S,
    MB,
    KnowledgeBase,
    MaterialLimits,
    MaterialRepository,
    MeetingMaterials,
)
from app.meetings import (
    AGENT_POLL_INTERVAL_S,
    EveryContents,
    JoinLimits,
    MeetingBridge,
    MeetingNotFoundError,
    MeetingRepository,
    Meetings,
    NotOwnerError,
)
from app.speech import Recognition, SpeechPipeline
from app.transcript.code_mixing import Transliterator
from app.transcript.live import Live
from app.transcript.model import MeetingId
from app.transcript.repository import TranscriptRepository
from app.verifier import (
    Gates,
    VerdictRepository,
    Verifier,
)
from app.voice import AddressJudge, AnswerTiming, Synthesis, Voice
from app.voice.answering import DEFAULT_ANSWER_TIMING

log = logging.getLogger(__name__)

_DAY_S = 24 * 60 * 60

API_PREFIX = "/api"


class InsecureConfigurationError(RuntimeError):
    """The app was asked to run outside development without every service key."""


_VENDOR_CONNECTIONS = httpx.Limits(
    max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEP_CONNECTIONS_S
)


def serve() -> FastAPI:
    """What uvicorn runs (`--factory app.main:serve`): the configured app, logging to its file."""
    settings = get_settings()
    log_file = configure_logging(settings)
    log.info("Starting CoCall (%s); logging to %s", settings.app_env, log_file)
    return create_app(settings)


@dataclass(frozen=True, kw_only=True)
class Overrides:
    """What to run with in place of the real thing, which `app.providers` chooses; None is the
    real one. `decision_models` are the Claim, web and subject gates."""

    speech: Speech | None = None
    model: Model | None = None
    fast_model: Model | None = None
    voice_model: StreamingModel | None = None
    tts: Synthesis | None = None
    transliterator: Transliterator | None = None
    authenticator: Authenticator | None = None
    knowledge_base: KnowledgeBase | None = None
    web: WebSearch | None = None
    decision_models: tuple[DecisionModel, DecisionModel, DecisionModel] | None = None
    moderation_model: DecisionModel | None = None
    screen_model: DecisionModel | None = None
    address_model: DecisionModel | None = None
    recognition: Recognition | None = None
    agent_poll_interval_s: float = AGENT_POLL_INTERVAL_S
    indexing_poll_interval_s: float = INDEXING_POLL_INTERVAL_S
    answer_timing: AnswerTiming = DEFAULT_ANSWER_TIMING
    artifact_model: Model | None = None
    artifact_writer: ArtifactWriter | None = None
    artifact_files: ArtifactFiles | None = None
    artifact_limits: ArtifactLimits = DEFAULT_ARTIFACT_LIMITS


@dataclass(frozen=True)
class _Models:
    """Each role's model, built once, before the app starts."""

    careful: Model
    fast: Model
    answer_panel: Model
    answer_meeting: Model
    voice: StreamingModel
    artifact: Model


@dataclass(frozen=True)
class _Setup:
    """What is settled before the app starts, so a wrong setting stops it there."""

    settings: Settings
    overrides: Overrides
    bridge_messages: BridgeMessages
    langfuse: Langfuse | None
    gateway: Gateway
    models: _Models
    material_limits: MaterialLimits


@dataclass(frozen=True)
class _Backend:
    """What every part of the running app is built on, open for as long as it runs."""

    setup: _Setup
    sessions: SessionFactory
    speaker: Synthesis
    bridge: MeetingBridge
    http: httpx.AsyncClient
    background: anyio.abc.TaskGroup
    lifetimes: MeetingLifetimes
    feed: Live[PanelEvent]
    transcripts: TranscriptRepository
    meetings: MeetingRepository


@dataclass(frozen=True)
class _Answering:
    """What judges Claims and answers questions."""

    verifier: Verifier
    verdicts: VerdictRepository
    answers: Answers
    asks: Asks


@dataclass(frozen=True)
class _LivePipeline:
    """What takes a meeting's speech and chat in, and answers there."""

    ingest: MeetingIngest
    voice: Voice
    invocations: ChatInvocations


def create_app(settings: Settings | None = None, overrides: Overrides | None = None) -> FastAPI:
    """The app: one speech pipeline shared by every meeting in the process, the language models
    and every other vendor."""
    setup = _set_up(settings or get_settings(), overrides or Overrides())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        async with _opened(setup) as backend:
            services, verifier = _composed(backend)
            app.state.services = services
            # Before anything runs that could start new work or speak in a meeting.
            await services.artifacts.fail_interrupted()
            await services.meetings.restore_mutes()
            _start_background(backend, services, verifier)
            yield

    return _web_app(setup.settings, lifespan, setup.material_limits.max_upload_bytes)


def _set_up(settings: Settings, overrides: Overrides) -> _Setup:
    _require_production_settings(settings)
    redact_tokens_in_server_logs()
    bridge_messages = providers.bridge_messages(settings)
    langfuse = langfuse_from_settings(settings)
    tracing.install(LangfuseTracer(langfuse) if langfuse else None)
    # Every model comes from the Gateway by role: through the shared guardrails (ADR 0016),
    # then out with its identifiers and credentials replaced by placeholders and back restored
    # for the role's audience (ADR 0017, 0024), traced as it leaves when Langfuse is configured
    # (ADR 0023).
    gateway = Gateway(
        settings,
        langfuse,
        fake_models=_fake_models(overrides),
        fake_streaming=_given({Role.VOICE: overrides.voice_model}),
        fake_decisions=_fake_decisions(overrides),
    )
    return _Setup(
        settings=settings,
        overrides=overrides,
        bridge_messages=bridge_messages,
        langfuse=langfuse,
        gateway=gateway,
        models=_Models(
            careful=gateway.model(Role.CAREFUL),
            fast=gateway.model(Role.FAST),
            answer_panel=gateway.model(Role.ANSWER_PANEL),
            answer_meeting=gateway.model(Role.ANSWER_MEETING),
            voice=gateway.streaming(Role.VOICE),
            artifact=gateway.model(Role.ARTIFACT),
        ),
        material_limits=MaterialLimits(
            max_upload_bytes=settings.material_max_upload_mb * MB,
            uploads_per_hour=settings.uploads_per_hour,
        ),
    )


@asynccontextmanager
async def _opened(setup: _Setup) -> AsyncGenerator[_Backend]:
    """The database, the vendors' connections and the background tasks. On the way out the tasks
    stop first, while what they use is still open."""
    settings = setup.settings
    engine = create_engine(settings.database_url)
    sessions = create_session_factory(engine)
    speaker = setup.overrides.tts or providers.synthesis(settings)
    try:
        async with (
            the_only_backend(engine),
            providers.meeting_bridge(settings) as bridge,
            httpx.AsyncClient(limits=_VENDOR_CONNECTIONS) as http,
            anyio.create_task_group() as background,
        ):
            # Built off the event loop, before the first request needs it.
            background.start_soon(anyio.to_thread.run_sync, privacy.warm_up)
            try:
                yield _Backend(
                    setup=setup,
                    sessions=sessions,
                    speaker=speaker,
                    bridge=bridge,
                    http=http,
                    background=background,
                    lifetimes=MeetingLifetimes(),
                    feed=Live[PanelEvent](),
                    transcripts=TranscriptRepository(sessions),
                    meetings=MeetingRepository(sessions),
                )
            finally:
                background.cancel_scope.cancel()
    finally:
        await speaker.aclose()
        await engine.dispose()
        if setup.langfuse is not None:
            # Sends the traces still buffered; blocking network I/O, so off the event loop.
            await anyio.to_thread.run_sync(setup.langfuse.shutdown)


def _composed(backend: _Backend) -> tuple[Services, Verifier]:
    """Every module, built and told of the others it listens to; nothing runs yet."""
    settings, overrides = backend.setup.settings, backend.setup.overrides
    screen = InjectionScreen(backend.setup.gateway.decisions(Role.INJECTION_SCREEN, backend.http))
    materials = MeetingMaterials(
        MaterialRepository(backend.sessions),
        overrides.knowledge_base or providers.knowledge_base(settings),
        backend.setup.models.fast,
        feed=backend.feed,
        limits=backend.setup.material_limits,
        screen=screen,
    )
    deck_themes = DeckThemes(ThemeRepository(backend.sessions))
    artifacts = _artifacts(backend, materials, deck_themes)
    authenticator = overrides.authenticator or providers.authenticator(backend.http, settings)
    users = UserRepository(backend.sessions, still_exists=authenticator.still_exists)
    meetings = _meetings(backend, EveryContents(materials, artifacts), users)
    answering = _answering(backend, materials, users, screen)
    pipeline = _live_pipeline(backend, answering, materials, meetings)

    users.when_email_changes(backend.meetings.move_delegate)
    meetings.heard_through(pipeline.ingest.hearing)
    meetings.when_voice_muted(pipeline.voice.mute)
    materials.when_purged(answering.verifier.forget_material)
    materials.when_purged(answering.asks.forget_material)
    # The post-call pass is a use case, not per-meeting state: started in the background, so a
    # long one never holds up status polling.
    backend.lifetimes.when_over(
        partial(_soon, backend.background, answering.verifier.judge_remaining)
    )
    services = Services(
        settings=settings,
        users=users,
        meetings=meetings,
        transcripts=backend.transcripts,
        materials=materials,
        asks=answering.asks,
        feed=backend.feed,
        verdicts=answering.verdicts,
        ingest=pipeline.ingest,
        authenticator=authenticator,
        voice=pipeline.voice,
        invocations=pipeline.invocations,
        exports=Exports(
            backend.setup.models.careful, ExportLimits(per_minute=settings.exports_per_minute)
        ),
        artifacts=artifacts,
        deck_themes=deck_themes,
    )
    return services, answering.verifier


def _meetings(backend: _Backend, contents: EveryContents, users: UserRepository) -> Meetings:
    settings = backend.setup.settings
    return Meetings(
        backend.meetings,
        backend.bridge,
        ingest_url_for=partial(ingest_url, settings),
        voice_page_url_for=partial(voice_page_url, settings),
        contents=contents,
        lifetimes=backend.lifetimes,
        feed=backend.feed,
        account_of=users.get,
        voice_available=not backend.setup.bridge_messages.transcribes,
        join_limits=JoinLimits(
            per_hour=settings.joins_per_hour, active=settings.active_meetings_per_owner
        ),
    )


def _fake_models(overrides: Overrides) -> dict[Role, Model]:
    return _given(
        {
            Role.CAREFUL: overrides.model,
            Role.ANSWER_PANEL: overrides.model,
            Role.ANSWER_MEETING: overrides.model,
            Role.FAST: overrides.fast_model,
            Role.ARTIFACT: overrides.artifact_model,
        }
    )


def _fake_decisions(overrides: Overrides) -> dict[Role, DecisionModel]:
    claim_gate, web_gate, subject_gate = overrides.decision_models or (None, None, None)
    return _given(
        {
            Role.CLAIM_GATE: claim_gate,
            Role.WEB_GATE: web_gate,
            Role.SUBJECT_GATE: subject_gate,
            Role.MODERATION: overrides.moderation_model,
            Role.INJECTION_SCREEN: overrides.screen_model,
            Role.ADDRESS_GATE: overrides.address_model,
        }
    )


def _artifacts(
    backend: _Backend,
    materials: MeetingMaterials,
    deck_themes: DeckThemes,
) -> Artifacts:
    settings, overrides = backend.setup.settings, backend.setup.overrides
    writer = overrides.artifact_writer or _artifact_writer(
        SourceGatherer(backend.transcripts, materials),
        backend.setup.models.artifact,
        backend.meetings.name_of,
        deck_themes.template,
    )
    return Artifacts(
        ArtifactRepository(backend.sessions),
        writer,
        overrides.artifact_files or providers.artifact_files(settings),
        backend.feed,
        backend.background,
        per_hour=settings.artifacts_per_hour,
        limits=overrides.artifact_limits,
        present_materials=partial(_present_materials, materials),
    )


def _answering(
    backend: _Backend,
    materials: MeetingMaterials,
    users: UserRepository,
    screen: InjectionScreen,
) -> _Answering:
    settings, gateway, http = backend.setup.settings, backend.setup.gateway, backend.http
    repository, models = backend.meetings, backend.setup.models
    web_search = backend.setup.overrides.web or providers.web_search(http, settings)
    # Answers and the Verifier draw on one share per meeting.
    web_shares = RateLimiter(settings.web_lookups_per_meeting_per_day, _DAY_S)
    verdicts = VerdictRepository(backend.sessions)
    verifier = Verifier(
        fast_model=models.fast,
        model=models.careful,
        # Claim, web (ADR 0011), then the subject gate before a Correction.
        gates=Gates(
            gateway.decisions(Role.CLAIM_GATE, http),
            settings.claim_threshold,
            gateway.decisions(Role.WEB_GATE, http),
            settings.web_threshold,
            gateway.decisions(Role.SUBJECT_GATE, http),
            settings.subject_threshold,
        ),
        transcripts=backend.transcripts,
        materials=materials,
        verdicts=verdicts,
        feed=backend.feed,
        web=web_search,
        web_checks_on=repository.web_checks_on,
        phase_of=repository.phase_of,
        private_names=repository.private_names,
        web_share=web_shares.try_acquire,
    )
    answers = Answers(
        models.answer_panel,
        models.fast,
        backend.transcripts,
        materials,
        voice_model=models.voice,
        meeting_model=models.answer_meeting,
        web=WebLookup(web_search, screen=screen),
        web_allowed=repository.web_checks_on if settings.answer_web_search else None,
        private_names=repository.private_names,
        moderation=Moderation(
            gateway.decisions(Role.MODERATION, http), lifetimes=backend.lifetimes
        ),
        web_share=web_shares.try_acquire,
        owner_name=partial(_owner_name, repository, users),
        owners_side=repository.owners_side,
    )
    asks = Asks(
        answers,
        AskRepository(backend.sessions),
        per_minute=settings.asks_per_minute,
        per_hour=settings.asks_per_hour,
    )
    return _Answering(verifier, verdicts, answers, asks)


def _live_pipeline(
    backend: _Backend,
    answering: _Answering,
    materials: MeetingMaterials,
    meetings: Meetings,
) -> _LivePipeline:
    settings, overrides = backend.setup.settings, backend.setup.overrides
    http, background, lifetimes = backend.http, backend.background, backend.lifetimes
    recorder = Recorder(
        overrides.transliterator or providers.transliterator(http, settings),
        backend.transcripts,
        backend.feed,
        answering.verifier.check,
        background,
    )
    limits = InvocationLimits(
        per_meeting_per_minute=settings.invocations_per_minute,
        per_sender_per_minute=settings.invocations_per_sender_per_minute,
    )
    rates = InvocationRates.of(limits)
    invocations = ChatInvocations(answering.answers, meetings, limits, rates, lifetimes=lifetimes)
    voice = Voice(
        answers=answering.answers,
        tts=backend.speaker,
        chat=meetings,
        record=recorder.accept,
        voice_on=backend.meetings.voice_on,
        per_meeting=rates.per_meeting,
        per_sender=rates.per_sender,
        notices=rates.notices,
        feed=backend.feed,
        speaks_to_agent=AddressJudge(
            backend.setup.gateway.decisions(Role.ADDRESS_GATE, http)
        ).speaks_to_agent,
        background=background,
        lifetimes=lifetimes,
        answer_timing=overrides.answer_timing,
    )
    ingest = MeetingIngest(
        messages=backend.setup.bridge_messages,
        speech=overrides.speech
        or SpeechPipeline(
            overrides.recognition or providers.recognition(settings),
            listen=voice.listen,
            language_of=providers.language_of(http, settings),
        ),
        recorder=recorder,
        keyterms=materials.keyterms,
        answer_chat=invocations.handle,
        background=background,
        lifetimes=lifetimes,
    )
    return _LivePipeline(ingest, voice, invocations)


def _start_background(backend: _Backend, services: Services, verifier: Verifier) -> None:
    """What runs for as long as the app does."""
    background, overrides = backend.background, backend.setup.overrides
    meetings, materials = services.meetings, services.materials
    background.start_soon(meetings.follow_agents, overrides.agent_poll_interval_s)
    background.start_soon(
        materials.follow_indexing,
        partial(_soon, background, verifier.recheck_after_indexing),
        overrides.indexing_poll_interval_s,
    )
    background.start_soon(materials.follow_screening, overrides.indexing_poll_interval_s)
    background.start_soon(verifier.sweep)
    background.start_soon(_purge_trash, meetings, materials, services.artifacts)
    background.start_soon(sample_loop_lag, services.ingest.live)


def _web_app(
    settings: Settings,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]],
    max_material_bytes: int,
) -> FastAPI:
    """The HTTP side: upload guards, errors in plain words, and every route."""
    # The whole backend is public at PUBLIC_BASE_URL (Recall streams to it); its map needn't be.
    development = settings.app_env == "development"
    app = FastAPI(
        title="CoCall",
        lifespan=lifespan,
        docs_url="/docs" if development else None,
        redoc_url="/redoc" if development else None,
        openapi_url="/openapi.json" if development else None,
    )
    for path, max_file_bytes in (
        ("/meetings/[^/]+/materials", max_material_bytes),
        ("/meetings/[^/]+/artifacts/outlines", MAX_OUTLINE_BYTES),
        ("/deck-themes", MAX_THEME_BYTES),
    ):
        app.add_middleware(
            UploadSizeLimit,
            max_file_bytes=max_file_bytes,
            path=API_PREFIX + path,
            signed_in=signed_in,
        )
    # Deleted while a request was adding to it, a meeting reads like any missing one.
    app.add_exception_handler(MeetingGoneError, meeting_not_found)
    app.add_exception_handler(MeetingNotFoundError, meeting_not_found)
    app.add_exception_handler(NotOwnerError, owner_only)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(Exception, unexpected)
    for router in routes.PANEL:
        app.include_router(router, prefix=API_PREFIX)
    for router in routes.RECALL:
        app.include_router(router)
    if development:
        app.include_router(routes.DEVELOPMENT, prefix=API_PREFIX)
    return app


async def _owner_name(
    meetings: MeetingRepository, users: UserRepository, meeting_id: UUID
) -> str | None:
    """The Owner's name as the meeting may read it; None for one with no name, never their
    email."""
    meeting = await meetings.get(meeting_id, include_deleted=True)
    owner = await users.get(meeting.owner_id) if meeting is not None else None
    return (owner.name or None) if owner is not None else None


async def _soon(
    background: anyio.abc.TaskGroup,
    work: Callable[[MeetingId], Awaitable[None]],
    meeting_id: MeetingId,
) -> None:
    """`work`, started in `background` rather than awaited, its failures logged and contained."""
    in_background(background, work, meeting_id)


def _artifact_writer(
    gatherer: SourceGatherer, model: Model, meeting_name: MeetingName, templates: Templates
) -> ArtifactWriter:
    """Documents, Spreadsheets and Decks, each drafted from the same sources; Decks drawn on
    `templates`, their Themes'."""
    return DraftingWriter(
        meeting_name,
        templates,
        document=DocumentDrafter(model, gatherer),
        spreadsheet=SheetDrafter(model, gatherer),
        deck=DeckDrafter(model, gatherer),
    )


async def _present_materials(materials: MeetingMaterials, meeting_id: UUID) -> set[UUID]:
    return {material.id for material in await materials.of_meeting(meeting_id)}


async def _purge_trash(
    meetings: Meetings, materials: MeetingMaterials, artifacts: Artifacts
) -> None:
    """Every hour, purge for good what has been in the Trash past its retention (ADR 0014)."""
    while True:
        try:
            await meetings.purge_expired()
            await materials.purge_expired()
            await artifacts.purge_expired()
        except Exception:
            log.exception("Couldn't purge the Trash this round")
        await anyio.sleep(PURGE_INTERVAL_S)


def _given[T](fakes: Mapping[Role, T | None]) -> dict[Role, T]:
    return {role: fake for role, fake in fakes.items() if fake is not None}


def _require_production_settings(settings: Settings) -> None:
    """Outside development, refuse to start rather than fail at a meeting's first use."""
    if settings.app_env == "development":
        return
    if missing := [
        name for name, value in providers.required_settings(settings).items() if not value
    ]:
        raise InsecureConfigurationError(f"Set {', '.join(missing)} outside development")
    # Ingest and voice page addresses carry their meeting's token; session cookies ride on the
    # frontend's (security review F11).
    base_urls = {
        "PUBLIC_BASE_URL": settings.public_base_url,
        "FRONTEND_BASE_URL": settings.frontend_base_url,
    }
    if plain := [name for name, url in base_urls.items() if not url.startswith("https://")]:
        raise InsecureConfigurationError(f"Use https:// for {', '.join(plain)} outside development")
