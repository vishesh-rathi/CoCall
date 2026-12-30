"""The only place configuration is read: validated variables from the environment.

Only what an operator varies per deployment: service keys and endpoints, models, the transcription
switch, plan and cost limits, the Agent's voice and logging. Tuning (timeouts, buffers,
thresholds) is a default of the dataclass in the module it tunes, and vendor URLs and protocol
facts stay with the module that owns them.
"""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _http_base_url(value: str) -> str:
    if not value.startswith(("https://", "http://")):
        raise ValueError("must be an http(s) URL")
    return value.rstrip("/")


type BaseUrl = Annotated[str, AfterValidator(_http_base_url)]

type ReasoningEffort = Literal["", "none", "minimal", "low", "medium", "high", "xhigh", "max"]
"""Each model supports only some of them; empty leaves it to the model."""

type LlmProviderName = Literal["openrouter", "gemini", "nvidia", "meshapi", "custom"]
"""A row each in `llm.providers`."""

type StructuredOutput = Literal["json_schema", "json_object"]

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
"""backend/app/core/config.py → the repository, where logs/ holds every service's log."""


def _from_repository_root(path: Path) -> Path:
    return path if path.expanduser().is_absolute() else REPOSITORY_ROOT / path


type RepositoryPath = Annotated[Path, AfterValidator(_from_repository_root)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"), extra="ignore", str_strip_whitespace=True
    )

    app_env: Literal["development", "test", "production"] = "production"
    """Safe default: only an explicit `development` may run without every service key."""
    database_url: str = Field(
        default="postgresql+asyncpg://cocall:cocall@localhost:5432/cocall",
        pattern=r"^postgresql\+asyncpg://",
    )
    public_base_url: BaseUrl = "http://localhost:8000"
    """Where Recall reaches the backend's ingest websocket; a tunnel in local development."""
    frontend_base_url: BaseUrl = "http://localhost:3000"
    """Where people open the frontend; it proxies /api/* to the backend (ADR 0009)."""

    recall_api_key: SecretStr = SecretStr("")
    recall_region_base_url: BaseUrl = "https://ap-northeast-1.recall.ai/api/v1"
    transcription_source: Literal["sarvam", "recall"] = "sarvam"
    """`recall` switches to Recall's built-in transcription, for debugging only (ADR 0005)."""

    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_max_concurrent_streams: int = Field(default=20, ge=1, le=100)
    """The Sarvam plan's concurrent websocket limit (20 on Pay as you go)."""

    llm_provider: LlmProviderName = "openrouter"
    """Who answers every language-model request (ADR 0025). Any but OpenRouter needs each model
    and effort setting below set too, as their defaults are for OpenRouter's models."""
    openrouter_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    nvidia_api_key: SecretStr = SecretStr("")
    meshapi_api_key: SecretStr = SecretStr("")
    llm_base_url: BaseUrl | Literal[""] = ""
    """Only for `custom`: any other OpenAI-compatible service's address, up to `/chat`."""
    llm_api_key: SecretStr = SecretStr("")
    """Only for `custom`."""
    llm_structured_output: StructuredOutput = "json_schema"
    """`json_object` for a provider or model that can't enforce a JSON schema: the schema goes in
    the prompt, and an answer that doesn't match it is an error."""
    decision_provider: Literal["auto", "openrouter", "llm"] = "auto"
    """Who runs the decision gates: OpenRouter's decision models, or (`llm`) `LLM_FAST_MODEL`
    asked for a probability. `auto`: OpenRouter's when `LLM_PROVIDER` is OpenRouter."""

    llm_model: str = Field(default="meta/muse-ember-1.1", min_length=1)
    """The model id, as the provider names it, for exports and Verdicts."""
    llm_effort: ReasoningEffort = "minimal"
    """How hard that model reasons first; empty leaves it to the model. Reasoning counts
    towards a Verdict's output limit: at `medium` or above, Muse Ember 1.1 is often cut off
    before it answers."""
    answer_llm_model: str = Field(default="meta/muse-ember-1.1", min_length=1)
    """The model id that answers questions, in meeting chat, the Panel and aloud."""
    answer_llm_effort: ReasoningEffort = "minimal"
    """How hard that model reasons first: the lowest it supports, as people wait for answers."""
    llm_fast_model: str = Field(default="anthropic/claude-haiku-5.5", min_length=1)
    """A cheap, fast model id for Claim spotting and picking keyterms."""

    claim_decision_model: str = Field(default="liquid/d1.3-ultra", min_length=1)
    """OpenRouter decision model asking whether an Utterance holds a Claim (ADR 0011, ticket 25)."""
    claim_threshold: float = Field(default=0.2, ge=0, le=1)
    """Below this, an Utterance gets no spotter call; set low, as a missed Claim is never caught."""
    web_decision_model: str = Field(default="google/gemini-decision-2", min_length=1)
    """OpenRouter decision model asking whether a Claim may be searched on the web."""
    web_threshold: float = Field(default=0.9, ge=0, le=1)
    """P(public and checkable) at or above which a Claim is Web-eligible."""
    subject_decision_model: str = Field(default="google/gemini-decision-2", min_length=1)
    """OpenRouter decision model asking, before a Correction, whether the quote is about the same
    plan, product and period as the Claim (`backend/evals/same_subject`)."""
    subject_threshold: float = Field(default=0.9, ge=0, le=1)
    """P(same subject) at or above which a contradiction from the Materials is a Correction: no
    false Correction got through at 0.9 in `backend/evals/same_subject`, a third of real ones
    were lost; the L3 test still catches 8 of 10 planted errors."""
    moderation_decision_model: str = Field(default="google/gemini-decision-2", min_length=1)
    """OpenRouter decision model judging what is asked of and said by CoCall in front of the
    whole meeting (security review F5)."""
    injection_decision_model: str = Field(default="google/gemini-decision-2", min_length=1)
    """OpenRouter decision model screening Material pages and web results for instructions aimed
    at CoCall (`backend/evals/injection`)."""

    address_decision_model: str = Field(default="google/gemini-decision-2", min_length=1)
    """OpenRouter decision model telling, when someone says the Agent's name with no pause after
    it, whether they spoke to it (`backend/evals/addressing`)."""

    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    """With both Langfuse keys set, every model request is traced to Langfuse (ADR 0023); with
    either empty, nothing is."""
    langfuse_base_url: BaseUrl = "https://cloud.langfuse.com"
    """The Langfuse region or self-hosted instance the keys belong to."""

    aws_region: str = "ap-south-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: SecretStr = SecretStr("")
    materials_bucket: str = ""
    """The private S3 bucket holding each Material's original and its split documents."""
    knowledge_base_id: str = ""
    knowledge_base_data_source_id: str = ""
    """The Knowledge Base's Custom data source, ingested directly, never synced (ADR 0010)."""

    tinyfish_api_key: SecretStr = SecretStr("")
    """TinyFish Search and Fetch, for web checks of Web-eligible Claims (ADR 0012)."""
    tinyfish_searches_per_minute: int = Field(default=30, ge=1, le=10_000)
    """The TinyFish plan's search rate; searches past it wait for the next minute."""
    tinyfish_fetches_per_day: int = Field(default=1_000, ge=1, le=10_000_000)
    """The TinyFish plan's daily fetch allowance; past it, nothing is fetched until tomorrow."""
    web_lookups_per_meeting_per_day: int = Field(default=100, ge=1, le=1_000_000)
    """One meeting's share of the day's web lookups (answers and Verifier checks together), so
    one meeting can't spend `tinyfish_fetches_per_day` for every other."""

    clerk_secret_key: SecretStr = SecretStr("")
    """Clerk's Backend API key: its session-token signing keys and users (ADR 0009)."""

    log_file: RepositoryPath = Field(default=Path("logs/backend.log"), validate_default=True)
    """The one backend log file, rotated in place. A relative path is from the repository root,
    wherever the backend is started from, so it sits in logs/ beside the frontend's log."""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    """The least severe entry the app's own loggers write; libraries write warnings and up."""

    asks_per_minute: int = Field(default=10, ge=1, le=1_000)
    """Asks per person per meeting; more get 429 until the minute has passed."""
    asks_per_hour: int = Field(default=60, ge=1, le=100_000)
    """Asks per person across all their meetings, so more meetings don't mean more spend."""
    joins_per_hour: int = Field(default=10, ge=1, le=10_000)
    """Meetings an Owner may send the Agent to an hour; each is a Recall bot and transcription
    billed by the hour (security review F2)."""
    active_meetings_per_owner: int = Field(default=3, ge=1, le=1_000)
    """Meetings an Owner may have the Agent in at once; ending or deleting one frees a place."""
    uploads_per_hour: int = Field(default=30, ge=1, le=10_000)
    """Materials a person may upload an hour; each is paid-for indexing and a keyterm call."""
    artifacts_per_hour: int = Field(default=5, ge=1, le=10_000)
    """Artifacts and Revisions a person may request an hour across meetings; each is a long
    frontier-model call (ADR 0019)."""
    exports_per_minute: int = Field(default=5, ge=1, le=1_000)
    """Transcript exports per meeting a minute; one already made for the same Transcript and
    options is served again without counting."""
    invocations_per_minute: int = Field(default=6, ge=1, le=1_000)
    """`@CoCall` answers per meeting, chat and spoken alike; more are ignored, so the call can't
    run up the bill."""
    invocations_per_sender_per_minute: int = Field(default=3, ge=1, le=1_000)
    answer_web_search: bool = True
    """Answers may look up public facts on the web (ADR 0016), in meetings with Web checks on;
    False turns web lookups off for every answer."""

    voice_speaker: str = ""
    """The Agent's voice in every language: a Bulbul v4 Flash speaker (`simran_enhi_companion`)
    or a cloned voice's ID from the Sarvam workspace (`svc-<uuid>`). Empty: `sarvam.tts`'s
    chosen voice per language."""
    voice_speakers: dict[str, str] = Field(default_factory=dict[str, str])
    """Per-language overrides of the above, e.g. {"ta-IN": "..."}."""
    voice_llm_model: str = ""
    """The model that writes spoken answers, streamed; empty means `ANSWER_LLM_MODEL`. It reasons
    at `ANSWER_LLM_EFFORT` either way."""
    artifact_llm_model: str = Field(default="anthropic/claude-sonnet-5.5", min_length=1)
    """The model id that writes Artifacts: Claude Sonnet 5.5, pinned apart from
    `LLM_MODEL` so a change there never changes how Artifacts are written. Its 1M-token context
    holds a whole Transcript."""

    material_max_upload_mb: int = Field(default=50, ge=1, le=100)
    """The largest file a Meeting Material may be; at most the 100 MB an Office file may unpack
    to (`materials.MaterialLimits`)."""


@lru_cache
def get_settings() -> Settings:
    return Settings()
