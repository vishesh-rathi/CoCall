"""Meeting use cases: join by link, see meetings, and the Recall ingest stream's lifecycle."""

import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit

from cocall.accounts import User
from cocall.meetings.access import can_view
from cocall.meetings.disclosure import disclosure_notice
from cocall.meetings.model import Meeting, MeetingStatus, Platform
from cocall.meetings.repository import MeetingRepository
from cocall.transcript.model import MeetingId

type IngestUrlFor = Callable[[str], str]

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


class UnsupportedMeetingUrlError(ValueError):
    def __init__(self, url: str) -> None:
        super().__init__(f"Not a Google Meet, Zoom or Teams link: {url!r}")
        self.url = url


class MeetingNotFoundError(LookupError):
    """No such meeting, or one the user may not see: callers can't tell which."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"No meeting {meeting_id} visible to this user")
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
        return [m for m in await self._repository.involving(user.id) if can_view(user, m)]

    async def get_for(self, user: User, meeting_id: MeetingId) -> Meeting:
        meeting = await self._repository.get(meeting_id)
        if meeting is None or not can_view(user, meeting):
            raise MeetingNotFoundError(meeting_id)
        return meeting

    async def audio_stream_opened(self, ingest_token: str) -> Meeting | None:
        """The meeting an ingest connection belongs to, now in call; None for an unknown token."""
        meeting = await self._repository.by_ingest_token(ingest_token)
        if meeting is None:
            return None
        return await self._repository.call_started(meeting.id, datetime.now(UTC))

    async def audio_stream_closed(self, meeting_id: MeetingId) -> None:
        await self._repository.call_ended(meeting_id, datetime.now(UTC))
