import time
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx2
import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from tests.api.conftest import PANEL_BASE

ISSUER = "https://accounts.google.com"
CLIENT_ID = "google-client-id"
CALLBACK = f"{PANEL_BASE}/api/auth/google/callback"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"


class FakeGoogle:
    """Google's OpenID endpoints, faked at the HTTP boundary with a locally made signing key.

    Authlib talks through httpx2, which respx doesn't intercept, so this patches its transport.
    """

    def __init__(self) -> None:
        self._key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
        self.claims: dict[str, Any] = {}
        self.token_requests: list[httpx2.Request] = []

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if request.method == "GET" and url == f"{ISSUER}/.well-known/openid-configuration":
            return httpx2.Response(200, json=self._discovery())
        if request.method == "GET" and url == JWKS_URI:
            return httpx2.Response(200, json=KeySet([self._key]).as_dict(private=False))
        if request.method == "POST" and url == TOKEN_ENDPOINT:
            await request.aread()
            self.token_requests.append(request)
            return httpx2.Response(200, json=self._token())
        raise AssertionError(f"Unexpected request to Google: {request.method} {url}")

    def _discovery(self) -> dict[str, Any]:
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/o/oauth2/v2/auth",
            "token_endpoint": TOKEN_ENDPOINT,
            "jwks_uri": JWKS_URI,
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    def _token(self) -> dict[str, Any]:
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": CLIENT_ID, "iat": now, "exp": now + 3600} | self.claims
        id_token = jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, self._key)
        return {
            "access_token": "google-access-token",
            "token_type": "Bearer",
            "expires_in": 3600,
            "id_token": id_token,
        }


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()

    async def handle(_transport: object, request: httpx2.Request) -> httpx2.Response:
        return await fake.handle(request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", handle)
    return fake


def start_sign_in(client: TestClient) -> dict[str, str]:
    response = client.get("/api/auth/google/sign-in", follow_redirects=False)
    assert response.status_code == 302
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{ISSUER}/o/oauth2/v2/auth"
    return {key: values[0] for key, values in parse_qs(location.query).items()}


def test_sign_in_sends_the_browser_to_google_with_the_panel_callback(
    client: TestClient, google: FakeGoogle
) -> None:
    query = start_sign_in(client)

    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == CALLBACK
    assert set(query["scope"].split()) == {"openid", "email", "profile"}


def test_returning_from_google_signs_the_user_in(client: TestClient, google: FakeGoogle) -> None:
    query = start_sign_in(client)
    email = f"{uuid4().hex[:12]}@example.com"
    google.claims = {
        "sub": "google-user-1",
        "email": email,
        "email_verified": True,
        "name": "Asha Rao",
        "nonce": query["nonce"],
    }

    response = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code", "state": query["state"]},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == f"{PANEL_BASE}/"
    assert client.get("/api/me").json() == {"email": email, "name": "Asha Rao"}
    assert parse_qs(google.token_requests[0].content.decode())["redirect_uri"] == [CALLBACK]


def test_an_unverified_google_email_is_not_signed_in(
    client: TestClient, google: FakeGoogle
) -> None:
    query = start_sign_in(client)
    google.claims = {
        "sub": "google-user-2",
        "email": f"{uuid4().hex[:12]}@example.com",
        "email_verified": False,
        "name": "Mallory",
        "nonce": query["nonce"],
    }

    response = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code", "state": query["state"]},
        follow_redirects=False,
    )

    assert response.headers["location"] == f"{PANEL_BASE}/sign-in?error=google"
    assert client.get("/api/me").status_code == 401


def test_a_callback_that_this_browser_did_not_start_is_rejected(
    client: TestClient, google: FakeGoogle
) -> None:
    response = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code", "state": "forged"},
        follow_redirects=False,
    )

    assert response.headers["location"] == f"{PANEL_BASE}/sign-in?error=google"
    assert client.get("/api/me").status_code == 401
    assert google.token_requests == []


def test_google_reporting_an_error_is_rejected(client: TestClient, google: FakeGoogle) -> None:
    query = start_sign_in(client)

    response = client.get(
        "/api/auth/google/callback",
        params={"error": "access_denied", "state": query["state"]},
        follow_redirects=False,
    )

    assert response.headers["location"] == f"{PANEL_BASE}/sign-in?error=google"
    assert client.get("/api/me").status_code == 401
