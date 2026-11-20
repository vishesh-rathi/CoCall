from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_env: Literal["development", "test", "production"] = "production"
    """Safe default: only an explicit `development` allows dev sign-in and placeholder secrets."""
    database_url: str = "postgresql+asyncpg://cocall:cocall@localhost:5432/cocall"
    # Where Recall reaches the backend (the ingest websocket); a tunnel in local development.
    public_base_url: str = "http://localhost:8000"
    # Where people open the Companion Panel; it proxies /api/* to the backend (ADR 0007).
    panel_base_url: str = "http://localhost:3000"

    recall_api_key: SecretStr = SecretStr("")
    recall_region_base_url: str = "https://ap-northeast-1.recall.ai/api/v1"
    bot_status_poll_s: float = 10.0
    """How often each joining or in-call meeting's bot is checked; it sets the meeting status."""

    transcription_source: Literal["sarvam", "recall"] = "sarvam"
    """`recall` switches to Recall's built-in transcription, for debugging only (ADR 0005)."""
    recall_transcription_provider: str = "soniox_streaming"

    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_max_concurrent_streams: int = 20
    sarvam_stt_ws_url: str = "wss://api.sarvam.ai/speech-to-text-realtime/ws"

    anthropic_api_key: SecretStr = SecretStr("")
    # Passed to the SDK explicitly so an ambient ANTHROPIC_BASE_URL is never picked up.
    anthropic_base_url: str = "https://api.anthropic.com"
    frontier_model: str = "claude-sonnet-5-5"
    """Verdicts, Q&A, Asks, Artifacts and the Clean Export."""

    google_discovery_url: str = "https://accounts.google.com/.well-known/openid-configuration"
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("change-me")


@lru_cache
def get_settings() -> Settings:
    return Settings()
