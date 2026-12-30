"""The FastAPI app: composes the services and mounts the frontend-facing routes and the Recall
ingest websocket. `serve` is what uvicorn runs; tests build the app with `create_app`."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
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
from app.api.deps import PanelChange, Services, signed_in
from app.api.errors import invalid_request, meeting_not_found, owner_only, unexpected
from app.api.ingest import ingest_url, redact_tokens_in_server_logs, voice_page_url
from app.api.upload_limit import UploadSizeLimit
from app.artifacts import (
    DEFAULT_ARTIFACT_LIMITS,
    MAX_OUTLINE_BYTES,
    MAX_THEME_BYTES,
    Artifact,
    ArtifactFiles,
    ArtifactKind,
    ArtifactLimits,
    ArtifactRepository,
    Artifacts,
    ArtifactWriter,
    DeckDrafter,
    DeckThemes,
    Drafter,
    KindWriter,
    SheetDrafter,
    Templates,
    ThemeRepository,
    deck_writer,
    document_writer,
    spreadsheet_writer,
)
from app.core import tracing
from app.core.audit import PURGE_INTERVAL_S
from app.core.background import in_background
from app.core.config import Settings, get_settings
from app.core.connections import KEEP_CONNECTIONS_S
from app.core.db import (
    MeetingGoneError,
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
    MeetingNotFoundError,
    MeetingRepository,
    Meetings,
    NotOwnerError,
)
from app.speech import Recognition, SpeechPipeline
from app.transcript.code_mixing import Transliterator
from app.transcript.live import Live
from app.transcript.model import MeetingId, Utterance
from app.transcript.repository import TranscriptRepository
from app.verifier import (
    Gates,
    Verdict,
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


def create_app(
    settings: Settings | None = None,
    *,
    speech: Speech | None = None,
    model: Model | None = None,
    fast_model: Model | None = None,
    voice_model: StreamingModel | None = None,
    tts: Synthesis | None = None,
    transliterator: Transliterator | None = None,
    authenticator: Authenticator | None = None,
    knowledge_base: KnowledgeBase | None = None,
    web: WebSearch | None = None,
    decision_models: tuple[DecisionModel, DecisionModel, DecisionModel] | None = None,
    moderation_model: DecisionModel | None = None,
    screen_model: DecisionModel | None = None,
    address_model: DecisionModel | None = None,
    recognition: Recognition | None = None,
    agent_poll_interval_s: float = AGENT_POLL_INTERVAL_S,
    indexing_poll_interval_s: float = INDEXING_POLL_INTERVAL_S,
    answer_timing: AnswerTiming = DEFAULT_ANSWER_TIMING,
    artifact_model: Model | None = None,
    artifact_writer: ArtifactWriter | None = None,
    artifact_files: ArtifactFiles | None = None,
    artifact_limits: ArtifactLimits = DEFAULT_ARTIFACT_LIMITS,
) -> FastAPI:
    """The app. Whatever isn't given is the real thing, as `app.providers` chooses it: one speech
    pipeline shared by every meeting in the process, the language models (`decision_models` are
    the Claim, web and subject gates) and every other vendor."""
    settings = settings or get_settings()
    _require_production_settings(settings)
    redact_tokens_in_server_logs()
    bridge_messages = providers.bridge_messages(settings)
    # Every model comes from the Gateway by role: through the shared guardrails (ADR 0016),
    # then out with its identifiers and credentials replaced by placeholders and back restored
    # for the role's audience (ADR 0017, 0024), traced as it leaves when Langfuse is configured
    # (ADR 0023).
    langfuse = langfuse_from_settings(settings)
    tracing.install(LangfuseTracer(langfuse) if langfuse else None)
    claim_gate, web_gate, subject_gate = decision_models or (None, None, None)
    gateway = Gateway(
        settings,
        langfuse,
        fake_models=_given(
            {
                Role.CAREFUL: model,
                Role.ANSWER_PANEL: model,
                Role.ANSWER_MEETING: model,
                Role.FAST: fast_model,
                Role.ARTIFACT: artifact_model,
            }
        ),
        fake_streaming=_given({Role.VOICE: voice_model}),
        fake_decisions=_given(
            {
                Role.CLAIM_GATE: claim_gate,
                Role.WEB_GATE: web_gate,
                Role.SUBJECT_GATE: subject_gate,
                Role.MODERATION: moderation_model,
                Role.INJECTION_SCREEN: screen_model,
                Role.ADDRESS_GATE: address_model,
            }
        ),
    )
    model = gateway.model(Role.CAREFUL)
    panel_model = gateway.model(Role.ANSWER_PANEL)
    meeting_model = gateway.model(Role.ANSWER_MEETING)
    fast_model = gateway.model(Role.FAST)
    voice_model = gateway.streaming(Role.VOICE)
    artifact_model = gateway.model(Role.ARTIFACT)
    material_limits = MaterialLimits(
        max_upload_bytes=settings.material_max_upload_mb * MB,
        uploads_per_hour=settings.uploads_per_hour,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)
        speaker = tts or providers.synthesis(settings)
        try:
            async with (
                the_only_backend(engine),
                providers.meeting_bridge(settings) as bridge,
                httpx.AsyncClient(limits=_VENDOR_CONNECTIONS) as http,
                anyio.create_task_group() as background,
            ):
                # Built off the event loop, before the first request needs it.
                background.start_soon(anyio.to_thread.run_sync, privacy.warm_up)
                transcripts = TranscriptRepository(session_factory)
                meeting_repository = MeetingRepository(session_factory)
                lifetimes = MeetingLifetimes()
                screen = InjectionScreen(gateway.decisions(Role.INJECTION_SCREEN, http))
                materials = MeetingMaterials(
                    MaterialRepository(session_factory),
                    knowledge_base or providers.knowledge_base(settings),
                    fast_model,
                    limits=material_limits,
                    screen=screen,
                )
                live_artifacts = Live[Artifact]()
                deck_themes = DeckThemes(ThemeRepository(session_factory))
                artifacts = Artifacts(
                    ArtifactRepository(session_factory),
                    artifact_writer
                    or _artifact_writer(
                        Drafter(artifact_model, transcripts, materials),
                        artifact_model,
                        meeting_repository.name_of,
                        deck_themes.template,
                    ),
                    artifact_files or providers.artifact_files(settings),
                    live_artifacts,
                    background,
                    per_hour=settings.artifacts_per_hour,
                    limits=artifact_limits,
                    present_materials=partial(_present_materials, materials),
                )
                sessions = authenticator or providers.authenticator(http, settings)
                users = UserRepository(session_factory, still_exists=sessions.still_exists)
                users.when_email_changes(meeting_repository.move_delegate)
                meetings = Meetings(
                    meeting_repository,
                    bridge,
                    ingest_url_for=partial(ingest_url, settings),
                    voice_page_url_for=partial(voice_page_url, settings),
                    contents=EveryContents(materials, artifacts),
                    lifetimes=lifetimes,
                    account_of=users.get,
                    voice_available=not bridge_messages.transcribes,
                    join_limits=JoinLimits(
                        per_hour=settings.joins_per_hour,
                        active=settings.active_meetings_per_owner,
                    ),
                )
                web_search = web or providers.web_search(http, settings)
                # Answers and the Verifier draw on one share per meeting.
                web_shares = RateLimiter(settings.web_lookups_per_meeting_per_day, _DAY_S)
                verdicts = VerdictRepository(session_factory)
                live_verdicts = Live[Verdict]()
                verifier = Verifier(
                    fast_model=fast_model,
                    model=model,
                    # Claim, web (ADR 0011), then the subject gate before a Correction.
                    gates=Gates(
                        gateway.decisions(Role.CLAIM_GATE, http),
                        settings.claim_threshold,
                        gateway.decisions(Role.WEB_GATE, http),
                        settings.web_threshold,
                        gateway.decisions(Role.SUBJECT_GATE, http),
                        settings.subject_threshold,
                    ),
                    transcripts=transcripts,
                    materials=materials,
                    verdicts=verdicts,
                    live=live_verdicts,
                    web=web_search,
                    web_checks_on=meeting_repository.web_checks_on,
                    phase_of=meeting_repository.phase_of,
                    private_names=meeting_repository.private_names,
                    web_share=web_shares.try_acquire,
                )
                moderation = Moderation(
                    gateway.decisions(Role.MODERATION, http), lifetimes=lifetimes
                )
                answers = Answers(
                    panel_model,
                    fast_model,
                    transcripts,
                    materials,
                    voice_model=voice_model,
                    meeting_model=meeting_model,
                    web=WebLookup(web_search, screen=screen),
                    web_allowed=meeting_repository.web_checks_on
                    if settings.answer_web_search
                    else None,
                    private_names=meeting_repository.private_names,
                    moderation=moderation,
                    web_share=web_shares.try_acquire,
                    owner_name=partial(_owner_name, meeting_repository, users),
                    owners_side=meeting_repository.owners_side,
                )
                asks = Asks(
                    answers,
                    AskRepository(session_factory),
                    per_minute=settings.asks_per_minute,
                    per_hour=settings.asks_per_hour,
                )
                live = Live[Utterance]()
                recorder = Recorder(
                    transliterator or providers.transliterator(http, settings),
                    transcripts,
                    live,
                    verifier.check,
                    background,
                )
                invocation_limits = InvocationLimits(
                    per_meeting_per_minute=settings.invocations_per_minute,
                    per_sender_per_minute=settings.invocations_per_sender_per_minute,
                )
                rates = InvocationRates.of(invocation_limits)
                invocations = ChatInvocations(
                    answers, meetings, invocation_limits, rates, lifetimes=lifetimes
                )
                voice = Voice(
                    answers=answers,
                    tts=speaker,
                    chat=meetings,
                    record=recorder.accept,
                    voice_on=meeting_repository.voice_on,
                    per_meeting=rates.per_meeting,
                    per_sender=rates.per_sender,
                    notices=rates.notices,
                    speaks_to_agent=AddressJudge(
                        gateway.decisions(Role.ADDRESS_GATE, http)
                    ).speaks_to_agent,
                    background=background,
                    lifetimes=lifetimes,
                    answer_timing=answer_timing,
                )
                ingest = MeetingIngest(
                    messages=bridge_messages,
                    speech=speech
                    or SpeechPipeline(
                        recognition or providers.recognition(settings),
                        listen=voice.listen,
                        language_of=providers.language_of(http, settings),
                    ),
                    recorder=recorder,
                    keyterms=materials.keyterms,
                    answer_chat=invocations.handle,
                    background=background,
                    lifetimes=lifetimes,
                )

                meetings.heard_through(ingest.hearing)
                materials.when_purged(verifier.forget_material)
                materials.when_purged(asks.forget_material)
                # The post-call pass is a use case, not per-meeting state: started in the
                # background, so a long one never holds up status polling.
                lifetimes.when_over(partial(_soon, background, verifier.judge_remaining))
                app.state.services = Services(
                    settings=settings,
                    users=users,
                    meetings=meetings,
                    transcripts=transcripts,
                    materials=materials,
                    asks=asks,
                    live=live,
                    verdicts=verdicts,
                    live_verdicts=live_verdicts,
                    ingest=ingest,
                    authenticator=sessions,
                    voice=voice,
                    invocations=invocations,
                    exports=Exports(model, ExportLimits(per_minute=settings.exports_per_minute)),
                    artifacts=artifacts,
                    live_artifacts=live_artifacts,
                    panel_changes=Live[PanelChange](),
                    deck_themes=deck_themes,
                )
                await artifacts.fail_interrupted()
                await _restore_mutes(meetings, voice, invocations)
                background.start_soon(meetings.follow_agents, agent_poll_interval_s)
                background.start_soon(
                    materials.follow_indexing,
                    partial(_soon, background, verifier.recheck_after_indexing),
                    indexing_poll_interval_s,
                )
                background.start_soon(materials.follow_screening, indexing_poll_interval_s)
                background.start_soon(verifier.sweep)
                background.start_soon(_purge_trash, meetings, materials, artifacts)
                background.start_soon(sample_loop_lag, ingest.live)
                try:
                    yield
                finally:
                    background.cancel_scope.cancel()
        finally:
            await speaker.aclose()
            await engine.dispose()
            if langfuse is not None:
                # Sends the traces still buffered; blocking network I/O, so off the event loop.
                await anyio.to_thread.run_sync(langfuse.shutdown)

    return _web_app(settings, lifespan, material_limits.max_upload_bytes)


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


async def _restore_mutes(meetings: Meetings, voice: Voice, invocations: ChatInvocations) -> None:
    """Mute again what was muted in meetings still on before a restart (security review F5)."""
    for meeting in await meetings.muted_while_active():
        if meeting.voice_muted:
            await voice.mute(meeting.id, True)
        if meeting.chat_muted:
            invocations.mute(meeting.id, True)


async def _soon(
    background: anyio.abc.TaskGroup,
    work: Callable[[MeetingId], Awaitable[None]],
    meeting_id: MeetingId,
) -> None:
    """`work`, started in `background` rather than awaited, its failures logged and contained."""
    in_background(background, work, meeting_id)


def _artifact_writer(
    drafter: Drafter, model: Model, meeting_name: MeetingName, templates: Templates
) -> ArtifactWriter:
    """Documents, Spreadsheets and Decks, each by its own writer from the same sources; Decks
    drawn on `templates`, their Themes'."""
    return KindWriter(
        {
            ArtifactKind.DOCUMENT: document_writer(drafter, meeting_name),
            ArtifactKind.SPREADSHEET: spreadsheet_writer(
                SheetDrafter(model, drafter), meeting_name
            ),
            ArtifactKind.DECK: deck_writer(DeckDrafter(model, drafter), meeting_name, templates),
        }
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
