"""Request-scoped access to the app's services and the signed-in user."""

import logging
from dataclasses import dataclass
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import Depends, HTTPException, Request, WebSocket, status
from starlette.requests import HTTPConnection

from app.accounts import User, UserRepository
from app.answers import Asks
from app.api.errors import CANT_CHECK_SIGN_IN, SIGN_IN
from app.artifacts import Artifact, Artifacts, DeckThemes
from app.core.config import Settings
from app.core.identity import Authenticator, IdentityUnavailableError
from app.export import Exports
from app.ingest import MeetingIngest
from app.invocations import ChatInvocations
from app.materials import MeetingMaterials
from app.meetings import Meeting, MeetingNotFoundError, Meetings
from app.transcript.live import Live
from app.transcript.model import Utterance
from app.transcript.repository import TranscriptRepository
from app.verifier import Verdict, VerdictRepository
from app.voice import Voice

log = logging.getLogger(__name__)

type PanelChange = Literal["materials_changed", "artifacts_changed", "chat_changed"]


@dataclass(frozen=True, slots=True)
class Services:
    settings: Settings
    users: UserRepository
    meetings: Meetings
    transcripts: TranscriptRepository
    materials: MeetingMaterials
    asks: Asks
    live: Live[Utterance]
    verdicts: VerdictRepository
    live_verdicts: Live[Verdict]
    panel_changes: Live[PanelChange]
    ingest: MeetingIngest
    authenticator: Authenticator
    voice: Voice
    invocations: ChatInvocations
    exports: Exports
    artifacts: Artifacts
    live_artifacts: Live[Artifact]
    deck_themes: DeckThemes


def get_services(connection: HTTPConnection) -> Services:
    return cast(Services, connection.app.state.services)


async def get_current_user(
    request: Request, services: Annotated[Services, Depends(get_services)]
) -> User:
    try:
        user = await signed_in_user(request, services)
    except IdentityUnavailableError as error:
        log.warning("Couldn't check a sign-in: %s", error)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, CANT_CHECK_SIGN_IN, headers={"Retry-After": "5"}
        ) from error
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, SIGN_IN)
    return user


async def signed_in(connection: HTTPConnection) -> bool:
    """Whether the request carries a valid session, without touching the user's account: for
    middleware that must refuse before a body is read."""
    return await get_services(connection).authenticator.identify(connection) is not None


async def signed_in_user(connection: HTTPConnection, services: Services) -> User | None:
    """The user whose session token came with this request or websocket, if any.

    Their account is their Clerk user's, whatever their email; Delegates, added by email, find
    their meetings by the verified one they have now. Raises IdentityUnavailableError.
    """
    identity = await services.authenticator.identify(connection)
    if identity is None:
        return None
    return await services.users.sign_in(
        clerk_user_id=identity.user_id, email=identity.email, name=identity.name
    )


WS_4401_SIGNED_OUT = 4401
"""Our own code: signing in again may mend it, where 1008 is final."""


class ViewerRefusedError(Exception):
    """The websocket is to be closed with `close_code`."""

    def __init__(self, close_code: int) -> None:
        super().__init__(f"Refused a viewer ({close_code})")
        self.close_code = close_code


async def websocket_viewer(websocket: WebSocket, meeting_id: UUID) -> tuple[User, Meeting]:
    """The signed-in user and the meeting, if they may see it (ADR 0002). Raises
    ViewerRefusedError: 4401 signed out, 1013 while Clerk can't say who they are, and 1008 for a
    meeting they may not see, missing or not. Browsers send cookies on cross-site websocket
    handshakes, so only the frontend may open one."""
    services = get_services(websocket)
    origin = websocket.headers.get("origin")
    if origin is not None and origin != services.settings.frontend_base_url:
        raise ViewerRefusedError(status.WS_1008_POLICY_VIOLATION)
    try:
        user = await signed_in_user(websocket, services)
    except IdentityUnavailableError as error:
        raise ViewerRefusedError(status.WS_1013_TRY_AGAIN_LATER) from error
    if user is None:
        raise ViewerRefusedError(WS_4401_SIGNED_OUT)
    try:
        return user, await services.meetings.get_for(user, meeting_id)
    except MeetingNotFoundError as error:
        raise ViewerRefusedError(status.WS_1008_POLICY_VIOLATION) from error


ServicesDep = Annotated[Services, Depends(get_services)]
CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_visible_meeting(
    meeting_id: UUID, user: CurrentUser, services: ServicesDep
) -> Meeting:
    """The path's meeting, if the signed-in user may see it (ADR 0002); 404 alike otherwise."""
    return await services.meetings.get_for(user, meeting_id)


VisibleMeeting = Annotated[Meeting, Depends(get_visible_meeting)]
"""Every route under `/meetings/{meeting_id}` that reads or adds to a meeting takes this."""
