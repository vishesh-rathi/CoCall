from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from cocall.api import create_app
from cocall.config import Settings

RECALL_BASE = "https://ap-northeast-1.recall.ai/api/v1"
PUBLIC_BASE = "https://cocall.example"
PANEL_BASE = "https://panel.cocall.example"


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url)


def make_settings(database_url: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "development",
        "database_url": database_url,
        "public_base_url": PUBLIC_BASE,
        "panel_base_url": PANEL_BASE,
        "recall_api_key": SecretStr("recall-test-key"),
        "recall_region_base_url": RECALL_BASE,
        "google_oauth_client_id": "google-client-id",
        "google_oauth_client_secret": SecretStr("google-client-secret"),
        "session_secret": SecretStr("a-test-session-secret"),
        # Bots are checked only by tests that fake Recall's status endpoint and opt in.
        "bot_status_poll_s": 3600.0,
    }
    return Settings(**(values | overrides))


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url=PANEL_BASE) as client:
        yield client


def sign_in(client: TestClient, email: str, name: str = "Asha Rao") -> None:
    """Sign in through the development-only shortcut."""
    response = client.post("/api/auth/dev-sign-in", json={"email": email, "name": name})
    assert response.status_code == 204, response.text
