from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.db import AnotherBackendRunningError
from app.main import InsecureConfigurationError, create_app
from tests.api.conftest import build_app, make_settings


def test_outside_development_the_app_refuses_to_start_without_clerk() -> None:
    settings = make_settings(
        "postgresql+asyncpg://unused", app_env="production", clerk_secret_key=SecretStr("")
    )

    with pytest.raises(InsecureConfigurationError, match="CLERK_SECRET_KEY"):
        create_app(settings)


@pytest.mark.parametrize(
    ("variable", "setting"),
    [("PUBLIC_BASE_URL", "public_base_url"), ("FRONTEND_BASE_URL", "frontend_base_url")],
)
def test_outside_development_the_app_refuses_a_plain_http_base_url(
    variable: str, setting: str
) -> None:
    settings = make_settings(
        "postgresql+asyncpg://unused",
        app_env="production",
        tinyfish_api_key=SecretStr("tinyfish-test-key"),
        aws_access_key_id="aws-test-key",
        aws_secret_access_key=SecretStr("aws-test-secret"),
        materials_bucket="materials",
        knowledge_base_id="kb",
        knowledge_base_data_source_id="ds",
        **{setting: "http://cocall.example"},
    )

    with pytest.raises(InsecureConfigurationError, match=f"https:// for {variable} outside"):
        create_app(settings)


def test_a_deploy_that_forgets_app_env_runs_as_production(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.chdir(tmp_path)  # away from any local .env

    settings = Settings()

    assert settings.app_env == "production"
    with pytest.raises(InsecureConfigurationError):
        create_app(settings)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PUBLIC_BASE_URL", "ftp://tunnel.example"),
        ("DATABASE_URL", "sqlite:///cocall.db"),
        ("SARVAM_MAX_CONCURRENT_STREAMS", "0"),
        ("TRANSCRIPTION_SOURCE", "whisper"),
        ("LLM_MODEL", "  "),
    ],
)
def test_an_invalid_environment_variable_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, variable: str, value: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        Settings()


def test_base_urls_lose_their_trailing_slash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PUBLIC_BASE_URL", " https://tunnel.example/ ")

    assert Settings().public_base_url == "https://tunnel.example"


def test_outside_development_every_service_key_is_required() -> None:
    settings = make_settings(
        "postgresql+asyncpg://unused",
        app_env="production",
        openrouter_api_key=SecretStr(""),
        sarvam_api_key=SecretStr(""),
    )

    with pytest.raises(InsecureConfigurationError, match="OPENROUTER_API_KEY, SARVAM_API_KEY"):
        create_app(settings)


def test_the_api_documentation_is_served_only_in_development(database_url: str) -> None:
    production = make_settings(
        database_url,
        app_env="production",
        tinyfish_api_key=SecretStr("tinyfish-test-key"),
        aws_access_key_id="aws-test-key",
        aws_secret_access_key=SecretStr("aws-test-secret"),
        materials_bucket="materials",
        knowledge_base_id="kb",
        knowledge_base_data_source_id="ds",
    )
    paths = ("/docs", "/redoc", "/openapi.json")

    with TestClient(build_app(production)) as client:
        assert [client.get(path).status_code for path in paths] == [404, 404, 404]
    with TestClient(build_app(make_settings(database_url))) as client:
        assert [client.get(path).status_code for path in paths] == [200, 200, 200]


def test_a_second_backend_on_the_same_database_refuses_to_start(settings: Settings) -> None:
    """Live Transcripts, voice state and rate limits are held in memory: a second worker or
    instance would split them, so it must not start at all."""
    with (
        TestClient(build_app(settings)),
        pytest.raises(AnotherBackendRunningError),
        TestClient(build_app(settings)),
    ):
        pass

    with TestClient(build_app(settings)):
        pass  # Once the first stops, another may start.
