from pathlib import Path

import pytest
from pydantic import SecretStr

from cocall.api import InsecureConfigurationError, create_app
from cocall.config import Settings
from tests.api.conftest import make_settings


@pytest.mark.parametrize("secret", ["", "change-me"])
def test_outside_development_the_app_refuses_a_placeholder_session_secret(secret: str) -> None:
    settings = make_settings("postgresql+asyncpg://unused", app_env="production")
    settings = settings.model_copy(update={"session_secret": SecretStr(secret)})

    with pytest.raises(InsecureConfigurationError):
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
