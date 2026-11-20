"""Meeting use cases: join, see, share with Delegates, delete, and the ingest stream's lifecycle."""

import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit

from cocall.accounts import User
from cocall.meetings.access import can_manage, can_view
from cocall.meetings.disclosure import disclosure_notice
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.meetings.repository import MeetingRepository
from cocall.transcript.model import MeetingId

type IngestUrlFor = Callable[[str], str]

logger = logging.getLogger(__name__)

_PLATFORM_HOSTS: dict[str, Platform] = {
    "meet.google.com": Platform.GOOGLE_MEET,
    "zoom.us": Platform.ZOOM,
    "zoom.com": Platform.ZOOM,
    "teams.microsoft.com": Platform.TEAMS,
    "teams.live.com": Platform.TEAMS,
}


class MeetingBridge(Protocol):
    """Sends the Agent into a meeting; Recall is the one implementation (ADR 0001)."""

    async def create_bot(
        self, *, meeting_url: str, audio_ingest_url: str, disclosure_notice: str
    ) -> str: ...

    async def leave(self, bot_id: str) -> None: ...


class UnsupportedMeetingUrlError(ValueError):
    def __init__(self, url: str) -> None:
        super().__init__(f"Not a Google Meet, Zoom or Teams link: {url!r}")
        self.url = url


class MeetingNotFoundError(LookupError):
    """No such meeting, or one the user may not see: callers can't tell which."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"No meeting {meeting_id} visible to this user")
        self.meeting_id = meeting_id


class NotOwnerError(PermissionError):
    """The user may see the meeting but the operation is the Owner's alone."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"Only the Owner of meeting {meeting_id} may do that")
        self.meeting_id = meeting_id


def platform_of(url: str) -> Platform:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https"):
        raise UnsupportedMeetingUrlError(url)
    for platform_host, platform in _PLATFORM_HOSTS.items():
        if host == platform_host or host.endswith("." + platform_host):
            return platform
    raise UnsupportedMeetingUrlError(url)


class Meetings:
    def __init__(
        self,
        repository: MeetingRepository,
        bridge: MeetingBridge,
        ingest_url_for: IngestUrlFor,
    ) -> None:
        self._repository = repository
        self._bridge = bridge
        self._ingest_url_for = ingest_url_for

    async def join(self, owner: User, meeting_url: str) -> Meeting:
        """Create a Meeting owned by `owner` and send the Agent, which discloses itself on joining.

        If the Agent can't be sent, the Meeting is kept as failed and the error propagates.
        """
        url = meeting_url.strip()
        platform = platform_of(url)
        ingest_token = secrets.token_urlsafe(32)
        meeting = await self._repository.create(
            owner_id=owner.id, platform=platform, url=url, ingest_token=ingest_token
        )
        try:
            bot_id = await self._bridge.create_bot(
                meeting_url=url,
                audio_ingest_url=self._ingest_url_for(ingest_token),
                disclosure_notice=disclosure_notice(owner.name or owner.email),
            )
        except Exception:
            await self._repository.set_status(meeting.id, MeetingStatus.FAILED)
            raise
        return await self._repository.agent_sent(meeting.id, bot_id)

    async def visible_to(self, user: User) -> list[Meeting]:
        return [m for m in await self._repository.involving(user) if can_view(user, m)]

    async def get_for(self, user: User, meeting_id: MeetingId) -> Meeting:
        meeting = await self._repository.get(meeting_id)
        if meeting is None or not can_view(user, meeting):
            raise MeetingNotFoundError(meeting_id)
        return meeting

    async def add_delegate(self, user: User, meeting_id: MeetingId, email: str) -> Meeting:
        await self._get_managed_by(user, meeting_id)
        return await self._repository.add_delegate(meeting_id, email)

    async def remove_delegate(self, user: User, meeting_id: MeetingId, email: str) -> Meeting:
        await self._get_managed_by(user, meeting_id)
        return await self._repository.remove_delegate(meeting_id, email)

    async def delete(self, user: User, meeting_id: MeetingId) -> None:
        """Delete the meeting and everything stored for it, once the Agent has left the call.

        If the Agent is in the call and can't be made to leave, the meeting is kept and the
        error propagates.
        """
        meeting = await self._get_managed_by(user, meeting_id)
        await self._send_agent_away(meeting)
        await self._repository.delete(meeting_id)

    async def _get_managed_by(self, user: User, meeting_id: MeetingId) -> Meeting:
        meeting = await self.get_for(user, meeting_id)
        if not can_manage(user, meeting):
            raise NotOwnerError(meeting_id)
        return meeting

    async def _send_agent_away(self, meeting: Meeting) -> None:
        if meeting.recall_bot_id is None:
            return
        if meeting.status == MeetingStatus.IN_CALL:
            await self._bridge.leave(meeting.recall_bot_id)
            return
        if meeting.status != MeetingStatus.JOINING:
            return
        # A joining Agent may already have given up (waiting-room timeout), so a failure here
        # must not make the meeting undeletable; its ingest token dies with the meeting anyway.
        try:
            await self._bridge.leave(meeting.recall_bot_id)
        except Exception:
            logger.warning("Agent for meeting %s didn't confirm leaving", meeting.id, exc_info=True)

    async def audio_stream_opened(self, ingest_token: str) -> Meeting | None:
        """The meeting an ingest connection belongs to, now in call; None for an unknown token."""
        meeting = await self._repository.by_ingest_token(ingest_token)
        if meeting is None:
            return None
        return await self._repository.call_started(meeting.id, datetime.now(UTC))

    async def audio_stream_closed(self, meeting_id: MeetingId) -> None:
        await self._repository.call_ended(meeting_id, datetime.now(UTC))
