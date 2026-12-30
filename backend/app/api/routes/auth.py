"""The signed-in user (ADR 0009); Clerk signs people in and out on the frontend."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentUser


class UserView(BaseModel):
    email: str
    name: str


router = APIRouter()


@router.get("/me")
async def me(user: CurrentUser) -> UserView:
    return UserView(email=user.email, name=user.name)
