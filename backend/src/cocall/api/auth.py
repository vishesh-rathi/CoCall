"""Sign-in, sign-out and the signed-in user (ADR 0007)."""

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from cocall.api.deps import CurrentUser, ServicesDep, start_session
from cocall.config import Settings


class UserView(BaseModel):
    email: str
    name: str


class DevSignIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=320)
    name: str = Field(min_length=1, max_length=200)


def auth_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/me")
    async def me(user: CurrentUser) -> UserView:  # pyright: ignore[reportUnusedFunction]
        return UserView(email=user.email, name=user.name)

    @router.post("/auth/sign-out", status_code=status.HTTP_204_NO_CONTENT)
    async def sign_out(request: Request) -> None:  # pyright: ignore[reportUnusedFunction]
        request.session.clear()

    if settings.app_env == "development":
        router.add_api_route(
            "/auth/dev-sign-in",
            _dev_sign_in,
            methods=["POST"],
            status_code=status.HTTP_204_NO_CONTENT,
            response_class=Response,
        )

    return router


async def _dev_sign_in(body: DevSignIn, request: Request, services: ServicesDep) -> None:
    """Sign in as anyone, without Google: only for local development."""
    user = await services.users.sign_in(email=body.email, name=body.name)
    start_session(request, user)
