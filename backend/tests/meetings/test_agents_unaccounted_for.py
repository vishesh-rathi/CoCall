"""One Agent per Owner and call, and none left in a call that CoCall has lost track of."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import anyio
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.accounts import User
from app.bridge import AgentNotSentError, BotPhase, BotStatus
from app.core.db import SessionFactory
from app.meetings import (
    JoinLimits,
    Meeting,
    MeetingRepository,
    Meetings,
    MeetingStatus,
    Platform,
    TooManyJoinsError,
)
from app.transcript.model import MeetingId
from tests.meetings.test_join_limits import MEET, Bridge, an_owner, another_call, meetings_with

EARLIER = "CAST(:by AS interval)"
LIMITS = JoinLimits(per_hour=3, active=3)


@dataclass
class Recall(Bridge):
    """Remembers each bot's meeting and phase; `lost` creates one but never says so."""

    delay_s: float = 0.0
    lost: bool = False
    unleavable: bool = False
    bots: dict[MeetingId, str] = field(default_factory=dict[MeetingId, str])
    phases: dict[str, BotPhase] = field(default_factory=dict[str, BotPhase])

    def __post_init__(self) -> None:
        super().__init__(self.delay_s)

    async def create_bot(
        self,
        *,
        meeting_id: MeetingId,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
        voice_page_url: str | None = None,
    ) -> str:
        await anyio.sleep(self.delay_s)
        bot_id = f"bot-{uuid4().hex}"
        self.sent.append(bot_id)
        self.bots[meeting_id] = bot_id
        self.phases[bot_id] = BotPhase.JOINING
        if self.lost:
            raise TimeoutError("Recall took too long")
        return bot_id

    async def bot_sent_for(self, meeting_id: MeetingId) -> str | None:
        return self.bots.get(meeting_id)

    async def bot_phase(self, bot_id: str) -> BotStatus:
        # The tables are shared by every test: other tests' bots stay as they are.
        return BotStatus(self.phases.get(bot_id, BotPhase.UNKNOWN))

    async def leave(self, bot_id: str) -> None:
        if self.unleavable:
            raise ConnectionError("Recall is down")
        if bot_id in self.phases:
            self.phases[bot_id] = BotPhase.LEFT


@pytest.fixture
async def owner(session_factory: SessionFactory) -> User:
    return await an_owner(session_factory)


@pytest.fixture
def repository(session_factory: SessionFactory) -> MeetingRepository:
    return MeetingRepository(session_factory)


async def follow(meetings: Meetings, for_s: float = 0.3) -> None:
    with anyio.move_on_after(for_s):
        await meetings.follow_agents(0.01)


async def follow_until(meetings: Meetings, done: Callable[[], Awaitable[bool]]) -> None:
    """Rounds of following until `done`, however slow the machine."""
    async with anyio.create_task_group() as group:
        group.start_soon(meetings.follow_agents, 0.01)
        with anyio.fail_after(10):
            while True:
                if await done():
                    break
                await anyio.sleep(0.01)
        group.cancel_scope.cancel()


async def aged(session_factory: SessionFactory, meeting_id: MeetingId, by: timedelta) -> None:
    async with session_factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE meetings SET created_at = created_at - CAST(:by AS interval) WHERE id = :id"
            ),
            {"by": by, "id": meeting_id},
        )
        await session.execute(
            text(
                "UPDATE agents_to_recall SET since = since - CAST(:by AS interval) "
                "WHERE meeting_id = :id"
            ),
            {"by": by, "id": meeting_id},
        )


async def current(repository: MeetingRepository, meeting_id: MeetingId) -> Meeting:
    meeting = await repository.get(meeting_id, include_deleted=True)
    assert meeting is not None
    return meeting


async def to_recall(repository: MeetingRepository) -> set[MeetingId]:
    return {agent.meeting_id for agent in await repository.to_recall()}


def none_to_recall(
    repository: MeetingRepository, meeting_id: MeetingId
) -> Callable[[], Awaitable[bool]]:
    async def done() -> bool:
        return meeting_id not in await to_recall(repository)

    return done


def has_status(
    repository: MeetingRepository, meeting_id: MeetingId, status: MeetingStatus
) -> Callable[[], Awaitable[bool]]:
    async def done() -> bool:
        return (await current(repository, meeting_id)).status is status

    return done


async def test_an_owner_joining_a_call_twice_gets_the_same_meeting_and_spends_nothing(
    session_factory: SessionFactory, owner: User
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=1, active=1))

    joined: list[MeetingId] = []

    async def join() -> None:
        joined.append((await meetings.join(owner, MEET)).id)

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(join)

    assert len(set(joined)) == 1
    assert len(bridge.sent) == 1


async def test_two_owners_each_keep_their_own_agent_in_one_call(
    session_factory: SessionFactory, owner: User
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, LIMITS)
    other = await an_owner(session_factory)

    first, second = await meetings.join(owner, MEET), await meetings.join(other, MEET)

    assert first.id != second.id
    assert len(bridge.sent) == 2


@pytest.mark.parametrize("how", ["left", "failed", "deleted"])
async def test_a_call_can_be_joined_again_once_its_meeting_is_over(
    session_factory: SessionFactory, owner: User, how: str
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, LIMITS)
    first = await meetings.join(owner, MEET)
    assert first.bot_id is not None
    if how == "deleted":
        await meetings.delete(owner, first.id)
    else:
        # Not yet noticed by a poll: joining again asks the bridge first.
        bridge.phases[first.bot_id] = BotPhase.LEFT if how == "left" else BotPhase.FAILED

    again = await meetings.join(owner, MEET)

    assert again.id != first.id
    assert len(bridge.sent) == 2


async def test_the_database_itself_refuses_a_second_meeting_for_the_call(
    owner: User, repository: MeetingRepository
) -> None:
    async def create() -> Meeting:
        return await repository.create(
            owner_id=owner.id,
            platform=Platform.GOOGLE_MEET,
            url=MEET,
            call_key="google_meet:abcdefghij",
            ingest_token=uuid4().hex,
        )

    first = await create()
    with pytest.raises(IntegrityError):
        await create()
    await repository.set_status(first.id, MeetingStatus.ENDED)
    await create()


async def test_an_agent_that_may_have_been_sent_is_found_and_recalled(
    session_factory: SessionFactory, owner: User, repository: MeetingRepository
) -> None:
    bridge = Recall(lost=True)
    meetings = meetings_with(session_factory, bridge, LIMITS)
    with pytest.raises(TimeoutError):
        await meetings.join(owner, MEET)
    [meeting] = await meetings.visible_to(owner)
    assert meeting.status is MeetingStatus.FAILED
    assert meeting.failure_reason == "CoCall couldn't be sent to the meeting."

    await follow_until(meetings, none_to_recall(repository, meeting.id))

    assert bridge.phases[bridge.bots[meeting.id]] is BotPhase.LEFT


async def test_an_agent_the_bridge_says_it_never_sent_is_not_looked_for(
    session_factory: SessionFactory, owner: User, repository: MeetingRepository
) -> None:
    class Refusing(Recall):
        async def create_bot(self, **_: object) -> str:
            raise AgentNotSentError("none free")

    meetings = meetings_with(session_factory, Refusing(), LIMITS)
    with pytest.raises(AgentNotSentError):
        await meetings.join(owner, MEET)

    [meeting] = await meetings.visible_to(owner)
    assert meeting.id not in await to_recall(repository)


async def test_an_agent_that_never_turns_up_is_looked_for_only_a_few_minutes(
    session_factory: SessionFactory, repository: MeetingRepository
) -> None:
    meetings = meetings_with(session_factory, Recall(), LIMITS)
    meeting_id = uuid4()
    await repository.recall_later(meeting_id, None)
    await follow(meetings)
    assert meeting_id in await to_recall(repository)

    await aged(session_factory, meeting_id, timedelta(minutes=6))
    await follow_until(meetings, none_to_recall(repository, meeting_id))


@pytest.mark.parametrize("permanently", [False, True])
async def test_a_deleted_meetings_agent_is_recalled_until_it_is_out(
    session_factory: SessionFactory,
    owner: User,
    repository: MeetingRepository,
    permanently: bool,
) -> None:
    bridge = Recall(unleavable=True)
    meetings = meetings_with(session_factory, bridge, LIMITS)
    meeting = await meetings.join(owner, MEET)
    assert meeting.bot_id is not None

    await meetings.delete(owner, meeting.id, permanently=permanently)
    await follow(meetings)
    assert bridge.phases[meeting.bot_id] is BotPhase.JOINING

    bridge.unleavable = False
    await follow_until(meetings, none_to_recall(repository, meeting.id))
    assert bridge.phases[meeting.bot_id] is BotPhase.LEFT


async def test_an_agent_that_cant_be_recalled_for_a_day_is_given_up_on(
    session_factory: SessionFactory, repository: MeetingRepository
) -> None:
    meetings = meetings_with(session_factory, Recall(unleavable=True), LIMITS)
    meeting_id = uuid4()
    await repository.recall_later(meeting_id, "bot-gone")
    await aged(session_factory, meeting_id, timedelta(hours=25))

    await follow_until(meetings, none_to_recall(repository, meeting_id))


async def stranded(
    repository: MeetingRepository, owner: User, *, in_call: bool = False
) -> MeetingId:
    """As if the process stopped between the bot being created and recorded."""
    meeting = await repository.create(
        owner_id=owner.id,
        platform=Platform.GOOGLE_MEET,
        url=another_call(),
        ingest_token=uuid4().hex,
    )
    if in_call:
        await repository.call_started(meeting.id, datetime.now(UTC))
    return meeting.id


@pytest.mark.parametrize(
    ("in_call", "status"), [(False, MeetingStatus.FAILED), (True, MeetingStatus.ENDED)]
)
async def test_a_meeting_whose_agent_was_never_recorded_doesnt_stay_open(
    session_factory: SessionFactory,
    owner: User,
    repository: MeetingRepository,
    in_call: bool,
    status: MeetingStatus,
) -> None:
    meetings = meetings_with(session_factory, Recall(), LIMITS)
    meeting_id = await stranded(repository, owner, in_call=in_call)
    await follow(meetings)
    assert not (await current(repository, meeting_id)).status.over  # it may still be being sent

    await aged(session_factory, meeting_id, timedelta(minutes=4))
    await follow_until(meetings, has_status(repository, meeting_id, status))


async def test_an_agent_that_was_sent_but_never_recorded_is_taken_up_again(
    session_factory: SessionFactory, owner: User, repository: MeetingRepository
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, LIMITS)
    meeting_id = await stranded(repository, owner, in_call=True)
    await aged(session_factory, meeting_id, timedelta(minutes=4))
    bridge.bots[meeting_id] = "bot-found-" + meeting_id.hex
    bridge.phases[bridge.bots[meeting_id]] = BotPhase.IN_CALL

    async def recorded() -> bool:
        return (await current(repository, meeting_id)).bot_id == bridge.bots[meeting_id]

    await follow_until(meetings, recorded)
    assert (await current(repository, meeting_id)).status is MeetingStatus.IN_CALL

    bridge.phases[bridge.bots[meeting_id]] = BotPhase.LEFT
    await follow_until(meetings, has_status(repository, meeting_id, MeetingStatus.ENDED))


async def test_joining_a_call_no_longer_heard_sends_a_fresh_agent_in_place_of_the_old(
    session_factory: SessionFactory, owner: User, repository: MeetingRepository
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=2, active=1))
    deaf: set[MeetingId] = set()
    meetings.heard_through(lambda meeting_id, _: meeting_id not in deaf)
    old = await meetings.join(owner, MEET)
    assert old.bot_id is not None
    bridge.phases[old.bot_id] = BotPhase.IN_CALL
    assert (await meetings.join(owner, MEET)).id == old.id
    deaf.add(old.id)
    bridge.unleavable = True

    fresh = await meetings.join(owner, MEET)

    assert fresh.id != old.id
    assert (await current(repository, old.id)).status is MeetingStatus.ENDED
    assert {m.id for m in await meetings.visible_to(owner)} == {old.id, fresh.id}
    assert await repository.active_count(owner.id) == 1
    bridge.unleavable = False
    await follow_until(meetings, none_to_recall(repository, old.id))
    assert bridge.phases[old.bot_id] is BotPhase.LEFT
    assert (await current(repository, fresh.id)).status is MeetingStatus.JOINING


async def test_a_meeting_no_longer_heard_is_kept_when_no_new_agent_may_be_sent(
    session_factory: SessionFactory, owner: User, repository: MeetingRepository
) -> None:
    bridge = Recall()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=1, active=3))
    meetings.heard_through(lambda _meeting_id, _: False)
    old = await meetings.join(owner, MEET)
    assert old.bot_id is not None
    bridge.phases[old.bot_id] = BotPhase.IN_CALL

    with pytest.raises(TooManyJoinsError):
        await meetings.join(owner, MEET)

    assert (await current(repository, old.id)).status is MeetingStatus.IN_CALL
