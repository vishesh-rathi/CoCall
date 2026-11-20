"""Meeting use cases: join, see, share with Delegates, delete, and following the Agent's status."""

import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit

import anyio

from cocall.accounts import User
from cocall.bridge import BotPhase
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


_OVER = (MeetingStatus.ENDED, MeetingStatus.FAILED)
_GONE = (BotPhase.LEFT, BotPhase.FAILED)


class MeetingBridge(Protocol):
    """Sends the Agent into a meeting and reports on it; Recall is the one implementation
    (ADR 0001). Its own report of the bot is the source of truth for the meeting's status."""

    async def create_bot(
        self, *, meeting_url: str, ingest_url: str, disclosure_notice: str
    ) -> str: ...

    async def bot_phase(self, bot_id: str) -> BotPhase: ...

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
                ingest_url=self._ingest_url_for(ingest_token),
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
        """Ask the Agent to leave unless the bridge says it already has.

        Only an Agent in the call keeps the meeting by failing to leave: a joining one may
        already have given up (waiting-room timeout), and its ingest token dies with the meeting.
        """
        if meeting.bot_id is None:
            return
        phase = BotPhase.UNKNOWN
        try:
            phase = await self._bridge.bot_phase(meeting.bot_id)
            if phase in _GONE:
                return
            await self._bridge.leave(meeting.bot_id)
        except Exception:
            if meeting.status == MeetingStatus.IN_CALL or phase == BotPhase.IN_CALL:
                raise
            logger.warning("Agent for meeting %s didn't confirm leaving", meeting.id, exc_info=True)

    async def follow_agents(self, interval_s: float) -> None:
        """Keep each active meeting's status in step with its Agent, until cancelled.

        Polled rather than pushed: Recall's status webhooks need per-region dashboard setup.
        Meetings are read afresh each round, so those active before a restart are followed too.
        """
        while True:
            await anyio.sleep(interval_s)
            try:
                await self._follow_agents_once()
            except Exception:
                # A failed round (database unreachable, meeting deleted meanwhile) must not stop
                # the following; the next round reads everything afresh.
                logger.exception("Couldn't follow the Agents this round")

    async def _follow_agents_once(self) -> None:
        async with anyio.create_task_group() as checks:
            for meeting in await self._repository.active():
                checks.start_soon(self._follow_agent, meeting)

    async def _follow_agent(self, meeting: Meeting) -> None:
        if meeting.bot_id is None:
            return
        try:
            phase = await self._bridge.bot_phase(meeting.bot_id)
        except Exception:
            # One unreachable bot must not stop the others' checks.
            logger.warning("Couldn't check the Agent of meeting %s", meeting.id, exc_info=True)
            return
        now = datetime.now(UTC)
        match phase:
            case BotPhase.IN_CALL:
                await self._repository.call_started(meeting.id, now)
            case BotPhase.LEFT:
                await self._repository.agent_left(meeting.id, now)
            case BotPhase.FAILED:
                await self._repository.agent_failed(meeting.id, now)
            case BotPhase.JOINING | BotPhase.UNKNOWN:
                pass

    async def ingest_opened(self, ingest_token: str) -> Meeting | None:
        """The meeting an ingest connection belongs to, now in call.

        None for an unknown token or a meeting already over: a meeting's status never goes back.
        """
        meeting = await self._repository.by_ingest_token(ingest_token)
        if meeting is None or meeting.status in _OVER:
            return None
        meeting = await self._repository.call_started(meeting.id, datetime.now(UTC))
        return None if meeting.status in _OVER else meeting
