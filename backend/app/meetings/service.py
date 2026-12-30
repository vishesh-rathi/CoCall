"""Meeting use cases: join, see, share with Delegates, delete, and following the Agent's status."""

import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import anyio

from app.accounts import User, UserId
from app.bridge import AgentNotSentError, BotPhase, BotStatus
from app.core.audit import retained_since
from app.core.lifetimes import MeetingLifetimes, Mute
from app.core.locks import KeyedLocks, meeting_files
from app.core.rate_limit import RateLimitedError, RateLimiter
from app.meetings.access import can_manage, can_view
from app.meetings.colleagues import are_colleagues
from app.meetings.disclosure import disclosure_notice
from app.meetings.failures import COULDNT_SEND, LINK_NOT_USABLE, NEVER_GOT_IN, failure_reason
from app.meetings.links import CallLink, read_link
from app.meetings.model import Meeting, MeetingStatus
from app.meetings.repository import AgentToRecall, MeetingRepository
from app.transcript.live import Change, Publisher
from app.transcript.model import MeetingId

type IngestUrlFor = Callable[[str], str]
type VoicePageUrlFor = Callable[[str], str]
type AccountOf = Callable[[UserId], Awaitable[User | None]]
type Hearing = Callable[[MeetingId, datetime | None], bool]
"""Whether a meeting in call since then is being heard, or may be again."""
type OnVoiceMuted = Callable[[MeetingId, bool], Awaitable[None]]

log = logging.getLogger(__name__)

AGENT_POLL_INTERVAL_S = 10.0
_HOUR_S = 3_600.0
_GONE = (BotPhase.LEFT, BotPhase.FAILED)
_ACTIVE = (MeetingStatus.JOINING, MeetingStatus.IN_CALL)

_SENT_WITHIN = timedelta(minutes=3)
"""A meeting still without an Agent this long after it was made has lost it: sending one takes
half a minute at most."""
_MAY_APPEAR_WITHIN = timedelta(minutes=5)
"""How long the bridge is asked for a bot that may or may not have been sent."""
_RECALLED_FOR = timedelta(days=1)
"""After this an Agent that couldn't be recalled is given up on: no call lasts longer."""

ACCESS_RECHECK_S = 15.0
"""How long someone whose access was taken away may still receive a live view, at most."""


class MeetingBridge(Protocol):
    """Sends the Agent into a meeting and reports on it; Recall is the one implementation
    (ADR 0001). Its own report of the bot is the source of truth for the meeting's status."""

    async def create_bot(
        self,
        *,
        meeting_id: MeetingId,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
        voice_page_url: str | None = None,
    ) -> str:
        """With `voice_page_url`, the Agent's camera and microphone are that page. Raises
        AgentNotSentError if none was sent; after any other error one may still turn up."""
        ...

    async def bot_sent_for(self, meeting_id: MeetingId) -> str | None:
        """The bot created for `meeting_id`, if the bridge has one."""
        ...

    async def bot_phase(self, bot_id: str) -> BotStatus: ...

    async def leave(self, bot_id: str) -> None: ...

    async def send_chat(self, bot_id: str, message: str) -> None: ...


class MeetingContents(Protocol):
    """What is stored outside the meeting's own rows: its Materials, which `materials` keeps,
    and its Artifacts' files, which `artifacts` keeps."""

    async def withdraw_meeting(self, meeting_id: MeetingId) -> None:
        """Best effort: what can't be withdrawn now must be before it is erased."""
        ...

    async def restore_meeting(self, meeting_id: MeetingId) -> None: ...

    async def erase_meeting(self, meeting_id: MeetingId) -> None: ...


class EveryContents:
    """Several modules' `MeetingContents` as one, each told in turn: Materials and Artifacts."""

    def __init__(self, *parts: MeetingContents) -> None:
        self._parts = parts

    async def withdraw_meeting(self, meeting_id: MeetingId) -> None:
        for part in self._parts:
            await part.withdraw_meeting(meeting_id)

    async def restore_meeting(self, meeting_id: MeetingId) -> None:
        for part in self._parts:
            await part.restore_meeting(meeting_id)

    async def erase_meeting(self, meeting_id: MeetingId) -> None:
        for part in self._parts:
            await part.erase_meeting(meeting_id)


@dataclass(frozen=True, slots=True)
class JoinLimits:
    """What one Owner may spend on Agents: each is a Recall bot plus transcription, billed by
    the hour (security review F2)."""

    per_hour: int = 10
    """Meetings an Owner may send the Agent to an hour, whether or not it got in; one it
    couldn't be sent to at all doesn't count."""
    active: int = 3
    """Meetings an Owner may have the Agent in at once (joining or in the call)."""


class TooManyJoinsError(RateLimitedError):
    """The Owner sent the Agent to `JoinLimits.per_hour` meetings in the last hour."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__("Too many meetings joined", retry_after_s)


class TooManyActiveMeetingsError(RuntimeError):
    """The Agent is already in `limit` of the Owner's meetings."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"The Agent is already in {limit} of this Owner's meetings")
        self.limit = limit


class MeetingOverError(RuntimeError):
    """The call has ended or the Agent never got in: there is nothing left to change."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"Meeting {meeting_id} is over")


class MeetingNotFoundError(LookupError):
    """No such meeting, or one the user may not see: callers can't tell which."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"No meeting {meeting_id} visible to this user")


class NotOwnerError(PermissionError):
    """The user may see the meeting but the operation is the Owner's alone."""

    def __init__(self, meeting_id: MeetingId) -> None:
        super().__init__(f"Only the Owner of meeting {meeting_id} may do that")


def _tidied(name: str | None) -> str | None:
    """A name with its spaces collapsed; None for none or only spaces."""
    tidied = " ".join((name or "").split())
    return tidied or None


class Meetings:
    def __init__(
        self,
        repository: MeetingRepository,
        bridge: MeetingBridge,
        ingest_url_for: IngestUrlFor,
        *,
        voice_page_url_for: VoicePageUrlFor,
        contents: MeetingContents,
        lifetimes: MeetingLifetimes,
        feed: Publisher[Change],
        account_of: AccountOf,
        voice_available: bool = True,
        join_limits: JoinLimits = JoinLimits(),
    ) -> None:
        """Without `voice_available` (Recall transcribes, so no Sarvam text holds the Wake
        Phrase), every meeting is joined with voice off, whatever the Owner asks. `lifetimes`
        hears of each meeting whose call ends, once, or that is deleted mid-call."""
        self._repository = repository
        self._bridge = bridge
        self._ingest_url_for = ingest_url_for
        self._voice_page_url_for = voice_page_url_for
        self._contents = contents
        self._voice_available = voice_available
        self._lifetimes = lifetimes
        self._feed = feed
        self._account_of = account_of
        self._join_limits = join_limits
        self._joins = RateLimiter(join_limits.per_hour, _HOUR_S)
        self._joining = KeyedLocks[UserId]()
        self._joining_call = KeyedLocks[str]()
        self._hearing: Hearing = lambda _meeting_id, _in_call_since: True
        self._mute_changes = KeyedLocks[MeetingId]()
        self._voice_mutes: list[OnVoiceMuted] = []

    def when_voice_muted(self, listener: OnVoiceMuted) -> None:
        """`listener` hears of each meeting's voice being muted or unmuted, as `lifetimes`
        already has it."""
        self._voice_mutes.append(listener)

    def heard_through(self, hearing: Hearing) -> None:
        """`hearing` says whether a call's audio still comes in; until set, it always does."""
        self._hearing = hearing

    def is_hearing(self, meeting: Meeting) -> bool:
        """False only when the Agent is in the call but will hear nothing more of it."""
        return meeting.status is not MeetingStatus.IN_CALL or self._hearing(
            meeting.id, meeting.started_at
        )

    async def join(
        self,
        owner: User,
        meeting_url: str,
        *,
        voice: bool = True,
        client_name: str | None = None,
    ) -> Meeting:
        """Create a Meeting owned by `owner` and send the Agent, which discloses itself on joining;
        with `voice`, anyone in the call may also ask it aloud (ADR 0015). `client_name`, the
        company the call is with, never goes into a web search.

        An Owner whose Agent is already in this call, or on its way, gets that Meeting back
        unchanged; unless it hears nothing any more (`is_hearing`), when that Meeting ends and
        a new Agent goes in its place. One Agent is enough for a team: a colleague of the
        Meeting's Owner (`are_colleagues`), or a Delegate, gets that Meeting too, as a Delegate.
        Anyone else sends their own.

        If the Agent can't be sent, the Meeting is kept as failed and the error propagates.
        Raises TooManyActiveMeetingsError or TooManyJoinsError past the Owner's `JoinLimits`,
        before anything is stored or sent.
        """
        url = meeting_url.strip()
        link = read_link(url)
        # One join at a time per Owner, so two at once can't both pass the count of active ones,
        # or both find the Agent not yet in the call; and one per call, so nor can two colleagues.
        async with self._joining.for_key(owner.id), self._joining_call.for_key(link.call_key):
            if meeting := await self._already_in(owner, link):
                return meeting
            if meeting := await self._shared_with(owner, link):
                return meeting
            await self._admit(owner)
            return await self._send_agent(
                owner, url, link, voice=voice, client_name=_tidied(client_name)
            )

    async def _already_in(self, owner: User, link: CallLink) -> Meeting | None:
        meeting = await self._repository.unfinished_for(owner.id, link.call_key)
        if meeting is None:
            return None
        # Its status may be a poll behind: an Agent just removed from the call can be sent again.
        await self._follow_agent(meeting)
        meeting = await self._repository.unfinished_for(owner.id, link.call_key)
        if meeting is None or self.is_hearing(meeting):
            return meeting
        # Refused before the old Meeting is ended, or the Owner would be left with neither.
        if wait_s := self._joins.retry_after(owner.id):
            raise TooManyJoinsError(wait_s)
        await self._retire(meeting)
        return None

    async def _shared_with(self, user: User, link: CallLink) -> Meeting | None:
        """Another Owner's Meeting in this call that `user` may share, now as its Delegate."""
        for found in await self._repository.unfinished_in(link.call_key):
            if not await self._may_share(user, found):
                continue
            await self._follow_agent(found)
            meeting = await self._repository.get(found.id)
            # Only its Owner may replace an Agent that hears nothing; this one is no use to anyone.
            if meeting is None or meeting.status.over or not self.is_hearing(meeting):
                continue
            if shared := await self._repository.share_with(meeting.id, user.email):
                log.info("Meeting %s is shared with a colleague joining the same call", meeting.id)
                return shared
        return None

    async def _may_share(self, user: User, meeting: Meeting) -> bool:
        if can_view(user, meeting):
            return True
        owner = await self._account_of(meeting.owner_id)
        return owner is not None and are_colleagues(user.email, owner.email)

    async def _retire(self, meeting: Meeting) -> None:
        """End the meeting, keeping it and its Transcript, and get its Agent out of the call."""
        now = datetime.now(UTC)
        await self._repository.recall_later(meeting.id, meeting.bot_id)
        if await self._repository.agent_left(meeting.id, now, NEVER_GOT_IN):
            await self._lifetimes.over(meeting.id)
        await self._recall(AgentToRecall(meeting.id, meeting.bot_id, now))

    async def _admit(self, owner: User) -> None:
        if await self._repository.active_count(owner.id) >= self._join_limits.active:
            log.warning("Refused a join: the Agent is in all of an Owner's meetings allowed")
            raise TooManyActiveMeetingsError(self._join_limits.active)
        if not self._joins.try_acquire(owner.id):
            log.warning("Refused a join: an Owner joined too many meetings this hour")
            raise TooManyJoinsError(self._joins.retry_after(owner.id))

    async def _send_agent(
        self, owner: User, url: str, link: CallLink, *, voice: bool, client_name: str | None
    ) -> Meeting:
        voice = voice and self._voice_available
        ingest_token = secrets.token_urlsafe(32)
        voice_token = secrets.token_urlsafe(32) if voice else None
        meeting = await self._repository.create(
            owner_id=owner.id,
            platform=link.platform,
            url=url,
            call_key=link.call_key,
            ingest_token=ingest_token,
            voice_token=voice_token,
            client_name=client_name,
        )
        try:
            bot_id = await self._bridge.create_bot(
                meeting_id=meeting.id,
                meeting_url=url,
                ingest_url=self._ingest_url_for(ingest_token),
                disclosure_notice=disclosure_notice(owner.name, voice=voice),
                voice_page_url=None
                if voice_token is None
                else self._voice_page_url_for(voice_token),
            )
        except Exception as error:
            self._joins.give_back(owner.id)
            refused = isinstance(error, AgentNotSentError)
            if not refused:
                # It timed out, say, with the bot perhaps created: it mustn't join unrecorded.
                await self._repository.recall_later(meeting.id, None)
            reason = LINK_NOT_USABLE if refused and error.bad_link else COULDNT_SEND
            await self._repository.failed_to_send(meeting.id, reason)
            raise
        try:
            return await self._repository.agent_sent(meeting.id, bot_id)
        except Exception:
            # An Agent no Meeting records would transcribe a call nobody can see or delete.
            await self._recall_unrecorded_agent(meeting.id, bot_id)
            await self._fail_quietly(meeting.id)
            raise

    async def _fail_quietly(self, meeting_id: MeetingId) -> None:
        """Mark the meeting Failed, so it isn't shown as Created; a database down enough to
        refuse this too leaves it to `_settle_unrecorded`."""
        try:
            await self._repository.failed_to_send(meeting_id, COULDNT_SEND)
        except Exception:
            log.exception("Couldn't mark meeting %s failed", meeting_id)

    async def _recall_unrecorded_agent(self, meeting_id: MeetingId, bot_id: str) -> None:
        try:
            await self._bridge.leave(bot_id)
        except Exception:
            log.exception("Couldn't recall Agent %s after failing to record it", bot_id)
            try:
                await self._repository.recall_later(meeting_id, bot_id)
            except Exception:
                log.exception("Couldn't keep Agent %s to be recalled later", bot_id)

    async def visible_to(self, user: User) -> list[Meeting]:
        return [m for m in await self._repository.involving(user) if can_view(user, m)]

    async def get_for(self, user: User, meeting_id: MeetingId) -> Meeting:
        meeting = await self._repository.get(meeting_id)
        if meeting is None or not can_view(user, meeting):
            raise MeetingNotFoundError(meeting_id)
        return meeting

    async def until_hidden(self, user: User, meeting_id: MeetingId) -> None:
        """Return once `user` may no longer see the meeting (removed as a Delegate, or the
        meeting moved to the Trash or purged), checked every `ACCESS_RECHECK_S` (security
        review F10)."""
        while True:
            await anyio.sleep(ACCESS_RECHECK_S)
            try:
                await self.get_for(user, meeting_id)
            except MeetingNotFoundError:
                return

    async def add_delegate(self, user: User, meeting_id: MeetingId, email: str) -> Meeting:
        await self._get_managed_by(user, meeting_id)
        return await self._repository.add_delegate(meeting_id, email)

    async def remove_delegate(self, user: User, meeting_id: MeetingId, email: str) -> Meeting:
        await self._get_managed_by(user, meeting_id)
        return await self._repository.remove_delegate(meeting_id, email)

    async def set_web_checks(self, user: User, meeting_id: MeetingId, on: bool) -> Meeting:
        await self._get_managed_by(user, meeting_id)
        return await self._repository.set_web_checks(meeting_id, on)

    async def set_on_owners_side(
        self, user: User, meeting_id: MeetingId, participant_key: str, on: bool
    ) -> Meeting:
        """Mark or unmark a participant as speaking for the Owner (the Owner's Side); the Owner
        and Delegates may, as both answer for the Owner's team in the Panel."""
        await self.get_for(user, meeting_id)
        return await self._repository.set_on_owners_side(meeting_id, participant_key, on)

    async def set_client_name(self, user: User, meeting_id: MeetingId, name: str | None) -> Meeting:
        """Name the company the call is with, or none; the Owner's to set, like Web checks."""
        await self._get_managed_by(user, meeting_id)
        return await self._repository.set_client_name(meeting_id, _tidied(name))

    async def delete(self, user: User, meeting_id: MeetingId, *, permanently: bool = False) -> None:
        """Send the Agent away, then hide the meeting and everything stored for it at once, in
        the Owner's Trash; or purge it now, `permanently` (a meeting already in the Trash too).

        If the Agent is in the call and can't be made to leave, the meeting is kept and the
        error propagates. If a permanent delete can't erase the meeting's files, the error
        propagates and the meeting stays in the Trash.
        """
        # A join exposes its row before the bridge returns its bot id. Wait for that
        # handoff so deletion can recall the bot, even when it is still joining.
        async with meeting_files.for_key(meeting_id):
            async with self._joining.for_key(user.id):
                meeting = await self._get_managed_by(user, meeting_id, include_deleted=permanently)
            if meeting.deleted_at is None:
                await self._send_agent_away(meeting)
                # Hidden before anything that needs file storage, whose failing must neither
                # keep a meeting whose Agent has left nor leave it half withdrawn.
                await self._repository.mark_deleted(meeting_id, by=user.email)
                if meeting.status in _ACTIVE:
                    # Status following skips deleted meetings, so it would never hear this end.
                    await self._lifetimes.over(meeting_id)
                await self._contents.withdraw_meeting(meeting_id)
            if permanently:
                await self._purge(meeting_id, by=user.email)

    async def mute(self, meeting_id: MeetingId, what: Mute, muted: bool) -> None:
        """Mute or unmute the Agent's voice or chat answers, stored so a restart keeps it, and in
        effect at once. One change at a time per meeting, so what is in effect is what was stored
        last. Raises MeetingOverError."""
        async with self._mute_changes.for_key(meeting_id):
            if not await self._repository.set_mute(meeting_id, what, muted):
                raise MeetingOverError(meeting_id)
            await self._put_into_effect(meeting_id, what, muted)
        if what is Mute.CHAT:  # The voice tells of its own state.
            self._feed.publish(meeting_id, Change.CHAT)

    async def restore_mutes(self) -> None:
        """Mute again what was muted in meetings still on before a restart (security review F5);
        listeners subscribe first."""
        for meeting in await self._repository.active():
            for what, muted in ((Mute.VOICE, meeting.voice_muted), (Mute.CHAT, meeting.chat_muted)):
                if muted:
                    await self._put_into_effect(meeting.id, what, True)

    async def _put_into_effect(self, meeting_id: MeetingId, what: Mute, muted: bool) -> None:
        self._lifetimes.mute(meeting_id, what, muted)
        if what is Mute.VOICE:
            for listener in self._voice_mutes:
                await listener(meeting_id, muted)

    async def trashed(self, user: User) -> list[Meeting]:
        """The meetings `user` owns that are in the Trash; only an Owner restores a meeting."""
        return await self._repository.trashed(user.id, since=retained_since())

    async def restore(self, user: User, meeting_id: MeetingId) -> Meeting:
        async with meeting_files.for_key(meeting_id):
            meeting = await self._repository.get(meeting_id, include_deleted=True)
            if meeting is None or meeting.deleted_at is None or meeting.owner_id != user.id:
                raise MeetingNotFoundError(meeting_id)
            restored = await self._repository.restore(meeting_id, trashed_since=retained_since())
            if restored is None:  # past its retention: as good as purged
                raise MeetingNotFoundError(meeting_id)
            await self._contents.restore_meeting(meeting_id)
            return restored

    async def purge_expired(self) -> None:
        """Each meeting past its retention purged on its own: one that fails (S3 refusing, say)
        is logged and tried again next round, and holds up none of the others."""
        for meeting in await self._repository.expired(retained_since()):
            try:
                async with meeting_files.for_key(meeting.id):
                    await self._purge(meeting.id, by=None)
            except Exception:
                log.exception("Couldn't purge meeting %s; trying again next round", meeting.id)

    async def _purge(self, meeting_id: MeetingId, *, by: str | None) -> None:
        await self._contents.erase_meeting(meeting_id)
        await self._repository.delete(meeting_id, by=by)

    async def _get_managed_by(
        self, user: User, meeting_id: MeetingId, *, include_deleted: bool = False
    ) -> Meeting:
        meeting = await self._repository.get(meeting_id, include_deleted=include_deleted)
        if meeting is None or not can_view(user, meeting):
            raise MeetingNotFoundError(meeting_id)
        if not can_manage(user, meeting):
            raise NotOwnerError(meeting_id)
        return meeting

    async def _send_agent_away(self, meeting: Meeting) -> None:
        """Ask the Agent to leave unless the bridge says it already has.

        Only an Agent in the call keeps the meeting by failing to leave. One still joining may
        already have given up (waiting-room timeout), or may yet get in: it is recalled until
        the bridge says it's out, whatever becomes of the meeting.
        """
        if meeting.bot_id is None:
            if not meeting.status.over:
                await self._repository.recall_later(meeting.id, None)
            return
        phase = BotPhase.UNKNOWN
        try:
            phase = (await self._bridge.bot_phase(meeting.bot_id)).phase
            if phase in _GONE:
                return
            await self._bridge.leave(meeting.bot_id)
        except Exception:
            if meeting.status == MeetingStatus.IN_CALL or phase == BotPhase.IN_CALL:
                raise
            log.warning("Agent for meeting %s didn't confirm leaving", meeting.id, exc_info=True)
            if not meeting.status.over:
                await self._repository.recall_later(meeting.id, meeting.bot_id)

    async def follow_agents(self, interval_s: float) -> None:
        """Keep each active meeting's status in step with its Agent, until cancelled.

        Polled rather than pushed: Recall's status webhooks need per-region dashboard setup.
        Meetings are read afresh each round, so those active before a restart are followed too.
        """
        while True:
            await anyio.sleep(interval_s)
            for step in (self._follow_agents_once, self._recall_agents, self._settle_unrecorded):
                try:
                    await step()
                except Exception:
                    # A failed round (database unreachable, meeting deleted meanwhile) must not
                    # stop the following; the next round reads everything afresh.
                    log.exception("Couldn't follow the Agents this round")

    async def _follow_agents_once(self) -> None:
        async with anyio.create_task_group() as checks:
            for meeting in await self._repository.active():
                checks.start_soon(self._follow_agent, meeting)

    async def _follow_agent(self, meeting: Meeting) -> None:
        try:
            await self._follow_agent_of(meeting)
        except Exception:
            # One unreachable bot or failed write must not cancel the other meetings' checks.
            log.warning("Couldn't check the Agent of meeting %s", meeting.id, exc_info=True)

    async def _follow_agent_of(self, meeting: Meeting) -> None:
        if meeting.bot_id is None:
            return
        status = await self._bridge.bot_phase(meeting.bot_id)
        # The bridge's time of the change, not now: a round may come seconds (or, after a
        # restart, days) later, and the meeting's length would grow by that much.
        at = _at_most_now(status.since)
        over = False
        match status.phase:
            case BotPhase.IN_CALL:
                await self._repository.call_started(meeting.id, at)
            case BotPhase.LEFT:
                reason = failure_reason(status.trouble, was_in_call=False)
                over = await self._repository.agent_left(meeting.id, at, reason)
            case BotPhase.FAILED:
                was_in = meeting.status is MeetingStatus.IN_CALL
                reason = failure_reason(status.trouble, was_in_call=was_in)
                over = await self._repository.agent_failed(meeting.id, at, reason)
            case BotPhase.JOINING | BotPhase.UNKNOWN:
                pass
        if over:
            await self._lifetimes.over(meeting.id)

    async def _recall_agents(self) -> None:
        """Try again to get out every Agent that couldn't be recalled when it should have been."""
        async with anyio.create_task_group() as recalls:
            for agent in await self._repository.to_recall():
                recalls.start_soon(self._recall, agent)

    async def _recall(self, agent: AgentToRecall) -> None:
        try:
            if await self._is_out(agent):
                await self._repository.recalled(agent.meeting_id)
        except Exception:
            log.warning(
                "Couldn't recall the Agent of meeting %s; trying again next round",
                agent.meeting_id,
                exc_info=True,
            )

    async def _is_out(self, agent: AgentToRecall) -> bool:
        """Whether nothing is left to recall; if something is, it is asked to leave."""
        waited = datetime.now(UTC) - agent.since
        if waited > _RECALLED_FOR:
            log.error("Gave up recalling the Agent of meeting %s", agent.meeting_id)
            return True
        bot_id = agent.bot_id or await self._bridge.bot_sent_for(agent.meeting_id)
        if bot_id is None:
            return waited > _MAY_APPEAR_WITHIN
        if agent.bot_id is None:
            await self._repository.recall_later(agent.meeting_id, bot_id)
        if (await self._bridge.bot_phase(bot_id)).phase in _GONE:
            return True
        await self._bridge.leave(bot_id)
        return False

    async def _settle_unrecorded(self) -> None:
        """Meetings whose Agent was never recorded, as the process or the database went away
        while it was being sent: record the one the bridge has, or end the meeting."""
        for meeting in await self._repository.without_agent(datetime.now(UTC) - _SENT_WITHIN):
            try:
                bot_id = await self._bridge.bot_sent_for(meeting.id)
                if bot_id is not None:
                    await self._repository.agent_sent(meeting.id, bot_id)
                elif await self._repository.agent_left(meeting.id, datetime.now(UTC), NEVER_GOT_IN):
                    await self._lifetimes.over(meeting.id)
            except Exception:
                log.warning("Couldn't settle meeting %s, which has no Agent", meeting.id)

    async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None:
        """The Agent posts in the meeting's chat, which everyone in the call sees.

        Only for answering an Invocation: the Agent never posts unprompted (ADR 0003).
        """
        meeting = await self._repository.get(meeting_id)
        if meeting is None or meeting.bot_id is None or meeting.status.over:
            log.info("Meeting %s is gone or over; not posting in its chat", meeting_id)
            return
        await self._bridge.send_chat(meeting.bot_id, message)

    async def voice_page_opened(self, voice_token: str) -> Meeting | None:
        """The meeting a voice page belongs to; None for an unknown token or a meeting that is
        over or in the Trash, so a leaked page address dies with its meeting."""
        meeting = await self._repository.by_voice_token(voice_token)
        if meeting is None or meeting.status.over:
            return None
        return meeting

    async def ingest_opened(self, ingest_token: str) -> Meeting | None:
        """The meeting an ingest connection belongs to, now in call.

        None for an unknown token or a meeting already over: a meeting's status never goes back.
        """
        meeting = await self._repository.by_ingest_token(ingest_token)
        if meeting is None or meeting.status.over:
            return None
        meeting = await self._repository.call_started(meeting.id, datetime.now(UTC))
        return None if meeting.status.over else meeting


def _at_most_now(at: datetime | None) -> datetime:
    now = datetime.now(UTC)
    return now if at is None or at > now else at
