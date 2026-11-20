"""Request-scoped access to the app's services and the signed-in user."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from starlette.requests import HTTPConnection

from cocall.accounts import User, UserRepository
from cocall.api.transcription import IngestSession
from cocall.config import Settings
from cocall.llm import Model
from cocall.meetings import MeetingNotFoundError, Meetings, NotOwnerError
from cocall.transcript.live import LiveTranscripts
from cocall.transcript.repository import TranscriptRepository

SESSION_USER_KEY = "user_id"


@dataclass(frozen=True, slots=True)
class Services:
    settings: Settings
    users: UserRepository
    meetings: Meetings
    transcripts: TranscriptRepository
    live: LiveTranscripts
    ingest: IngestSession
    model: Model


def get_services(connection: HTTPConnection) -> Services:
    return cast(Services, connection.app.state.services)


async def get_current_user(
    request: Request, services: Annotated[Services, Depends(get_services)]
) -> User:
    user = await signed_in_user(request, services.users)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in first")
    return user


async def signed_in_user(connection: HTTPConnection, users: UserRepository) -> User | None:
    """The user whose session cookie came with this request or websocket, if any."""
    user_id = connection.session.get(SESSION_USER_KEY)
    if not isinstance(user_id, str):
        return None
    return await users.get(UUID(user_id))


@asynccontextmanager
async def meeting_access_errors() -> AsyncGenerator[None]:
    """Answers the access policy's refusals: 404 for a meeting the user may not see, 403 for
    an Owner-only operation by a Delegate."""
    try:
        yield
    except MeetingNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such meeting") from error
    except NotOwnerError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the Owner can do that") from error


def start_session(request: Request, user: User) -> None:
    request.session.clear()
    request.session[SESSION_USER_KEY] = str(user.id)


ServicesDep = Annotated[Services, Depends(get_services)]
CurrentUser = Annotated[User, Depends(get_current_user)]
