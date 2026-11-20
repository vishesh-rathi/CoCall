"""Sign-in, sign-out and the signed-in user (ADR 0007)."""

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from cocall.api.deps import CurrentUser, ServicesDep, start_session


class UserView(BaseModel):
    email: str
    name: str


class DevSignIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=320)
    name: str = Field(min_length=1, max_length=200)


router = APIRouter()


@router.get("/me")
async def me(user: CurrentUser) -> UserView:
    return UserView(email=user.email, name=user.name)


@router.post("/auth/sign-out", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out(request: Request) -> None:
    request.session.clear()


dev_router = APIRouter()
"""Included only when `APP_ENV=development`."""


@dev_router.post(
    "/auth/dev-sign-in", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
async def dev_sign_in(body: DevSignIn, request: Request, services: ServicesDep) -> None:
    """Sign in as anyone, without Google: only for local development."""
    user = await services.users.sign_in(email=body.email, name=body.name)
    start_session(request, user)
