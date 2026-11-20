"""Google sign-in through Authlib (ADR 0007); the only module that talks to Google."""

import logging
from typing import Annotated, Any, Protocol, Self, cast

from authlib.integrations.starlette_client import (  # pyright: ignore[reportMissingTypeStubs]
    OAuth,
    OAuthError,
)
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, ValidationError
from starlette.requests import HTTPConnection

from cocall.api.deps import ServicesDep, start_session
from cocall.config import Settings

CALLBACK_PATH = "/api/auth/google/callback"

logger = logging.getLogger(__name__)


class _GoogleIdentity(BaseModel):
    email: str
    email_verified: bool
    name: str


class _GoogleClient(Protocol):
    """The typed slice of Authlib's untyped Starlette client that CoCall uses."""

    async def authorize_redirect(self, request: Request, redirect_uri: str) -> Response: ...

    async def authorize_access_token(self, request: Request) -> dict[str, Any]: ...


class _OAuthRegistry(Protocol):
    def register(self, name: str, **kwargs: Any) -> _GoogleClient: ...


class GoogleSignInError(Exception):
    """Google didn't vouch for a verified email, or the callback wasn't one we started."""


class GoogleSignIn:
    """Google's side of signing in: the redirect out, and the verified identity coming back."""

    def __init__(self, client: _GoogleClient, panel_base_url: str) -> None:
        self._client = client
        self.panel_base_url = panel_base_url.rstrip("/")

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        oauth = cast(_OAuthRegistry, OAuth())
        client = oauth.register(
            name="google",
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret.get_secret_value(),
            server_metadata_url=settings.google_discovery_url,
            client_kwargs={"scope": "openid email profile"},
        )
        return cls(client, settings.panel_base_url)

    async def redirect(self, request: Request) -> Response:
        # The callback goes through the Panel's /api rewrite so the cookie lands on its origin.
        return await self._client.authorize_redirect(request, self.panel_base_url + CALLBACK_PATH)

    async def verified_identity(self, request: Request) -> _GoogleIdentity:
        try:
            token = await self._client.authorize_access_token(request)
            identity = _GoogleIdentity.model_validate(token.get("userinfo") or {})
        except (OAuthError, ValidationError) as error:
            raise GoogleSignInError(str(error)) from error
        if not identity.email_verified:
            raise GoogleSignInError(f"Google has not verified {identity.email}")
        return identity


def get_google(connection: HTTPConnection) -> GoogleSignIn:
    return cast(GoogleSignIn, connection.app.state.google)


GoogleDep = Annotated[GoogleSignIn, Depends(get_google)]

router = APIRouter()


@router.get("/auth/google/sign-in")
async def sign_in(request: Request, google: GoogleDep) -> Response:
    return await google.redirect(request)


@router.get("/auth/google/callback")
async def callback(request: Request, google: GoogleDep, services: ServicesDep) -> RedirectResponse:
    panel = google.panel_base_url
    try:
        identity = await google.verified_identity(request)
    except GoogleSignInError:
        logger.warning("Google sign-in failed", exc_info=True)
        return RedirectResponse(f"{panel}/sign-in?error=google", status_code=302)
    user = await services.users.sign_in(email=identity.email, name=identity.name)
    start_session(request, user)
    return RedirectResponse(f"{panel}/", status_code=302)
