from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from cocall.api import create_app
from tests.api.conftest import PANEL_BASE, make_settings, sign_in


def an_email() -> str:
    return f"{uuid4().hex[:12]}@example.com"


def test_a_signed_in_user_can_see_who_they_are(client: TestClient) -> None:
    email = an_email()

    sign_in(client, email, name="Asha Rao")

    response = client.get("/api/me")
    assert response.status_code == 200
    assert response.json() == {"email": email, "name": "Asha Rao"}


def test_the_session_cookie_is_http_only(client: TestClient) -> None:
    response = client.post("/api/auth/dev-sign-in", json={"email": an_email(), "name": "Asha"})

    assert "httponly" in response.headers["set-cookie"].lower()


def test_without_signing_in_there_is_no_user(client: TestClient) -> None:
    assert client.get("/api/me").status_code == 401


def test_signing_out_ends_the_session(client: TestClient) -> None:
    sign_in(client, an_email())

    assert client.post("/api/auth/sign-out").status_code == 204

    assert client.get("/api/me").status_code == 401


def test_signing_in_again_with_the_same_email_is_the_same_user(client: TestClient) -> None:
    email = an_email()
    sign_in(client, email.upper(), name="Asha")
    sign_in(client, email, name="Asha Rao")

    assert client.get("/api/me").json() == {"email": email, "name": "Asha Rao"}


@pytest.mark.parametrize("app_env", ["test", "production"])
def test_the_development_shortcut_is_disabled_outside_development(
    database_url: str, app_env: str
) -> None:
    settings = make_settings(database_url, app_env=app_env)

    with TestClient(create_app(settings), base_url=PANEL_BASE) as client:
        response = client.post(
            "/api/auth/dev-sign-in", json={"email": an_email(), "name": "Mallory"}
        )

        assert response.status_code == 404
        assert client.get("/api/me").status_code == 401
