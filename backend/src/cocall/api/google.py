"""Google sign-in through Authlib (ADR 0007); the only module that talks to Google."""

import logging
from typing import Any, Protocol, cast

from authlib.integrations.starlette_client import (  # pyright: ignore[reportMissingTypeStubs]
    OAuth,
    OAuthError,
)
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, ValidationError

from cocall.api.deps import ServicesDep, start_session
from cocall.config import Settings

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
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


def google_router(settings: Settings) -> APIRouter:
    router = APIRouter()
    google = _register_google(settings)
    panel = settings.panel_base_url.rstrip("/")
    # The callback goes through the Panel's /api rewrite so the session cookie lands on its origin.
    callback_url = panel + CALLBACK_PATH

    @router.get("/auth/google/sign-in")
    async def sign_in(request: Request) -> Response:  # pyright: ignore[reportUnusedFunction]
        return await google.authorize_redirect(request, callback_url)

    @router.get("/auth/google/callback")
    async def callback(  # pyright: ignore[reportUnusedFunction]
        request: Request, services: ServicesDep
    ) -> RedirectResponse:
        try:
            identity = await _verified_identity(google, request)
        except GoogleSignInError:
            logger.warning("Google sign-in failed", exc_info=True)
            return RedirectResponse(f"{panel}/sign-in?error=google", status_code=302)
        user = await services.users.sign_in(email=identity.email, name=identity.name)
        start_session(request, user)
        return RedirectResponse(f"{panel}/", status_code=302)

    return router


def _register_google(settings: Settings) -> _GoogleClient:
    oauth = cast(_OAuthRegistry, OAuth())
    return oauth.register(
        name="google",
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
        server_metadata_url=GOOGLE_DISCOVERY_URL,
        client_kwargs={"scope": "openid email profile"},
    )


async def _verified_identity(google: _GoogleClient, request: Request) -> _GoogleIdentity:
    try:
        token = await google.authorize_access_token(request)
        identity = _GoogleIdentity.model_validate(token.get("userinfo") or {})
    except (OAuthError, ValidationError) as error:
        raise GoogleSignInError(str(error)) from error
    if not identity.email_verified:
        raise GoogleSignInError(f"Google has not verified {identity.email}")
    return identity
