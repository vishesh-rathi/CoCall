import pytest
from pydantic import SecretStr

from cocall.api import InsecureConfigurationError, create_app
from tests.api.conftest import make_settings


@pytest.mark.parametrize("secret", ["", "change-me"])
def test_outside_development_the_app_refuses_a_placeholder_session_secret(secret: str) -> None:
    settings = make_settings("postgresql+asyncpg://unused", app_env="production")
    settings = settings.model_copy(update={"session_secret": SecretStr(secret)})

    with pytest.raises(InsecureConfigurationError):
        create_app(settings)
