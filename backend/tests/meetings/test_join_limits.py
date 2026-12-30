"""What one Owner may spend on Agents (security review F2): a few meetings at once, and a
number an hour; past either, nothing is stored or sent."""

from datetime import UTC, datetime
from itertools import count
from random import choices
from string import ascii_lowercase
from uuid import uuid4

import anyio
import pytest

from app.accounts import User
from app.bridge import BotPhase, BotStatus
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes
from app.materials import MaterialRepository, MeetingMaterials
from app.meetings import (
    JoinLimits,
    MeetingRepository,
    Meetings,
    TooManyActiveMeetingsError,
    TooManyJoinsError,
)
from app.transcript.live import Change, Live
from app.transcript.model import MeetingId
from tests.fakes.accounts import accounts, signed_in
from tests.llm.scripted_model import NO_KEYTERMS
from tests.materials.fake_knowledge_base import FakeKnowledgeBase

MEET = "https://meet.google.com/abc-defg-hij"


def another_call() -> str:
    """A link to a call nobody is in yet."""
    code = "".join(choices(ascii_lowercase, k=10))
    return f"https://meet.google.com/{code[:3]}-{code[3:7]}-{code[7:]}"


class Bridge:
    """Sends bots after `delay_s`, numbering them; `failing` makes the next one fail."""

    def __init__(self, delay_s: float = 0.0) -> None:
        self.sent: list[str] = []
        self.failing = False
        self._delay_s = delay_s
        self._ids = count(1)

    async def create_bot(
        self,
        *,
        meeting_id: MeetingId,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
        voice_page_url: str | None = None,
    ) -> str:
        await anyio.sleep(self._delay_s)
        if self.failing:
            raise RuntimeError("Recall is down")
        bot_id = f"bot-{next(self._ids)}-{uuid4().hex[:6]}"
        self.sent.append(bot_id)
        return bot_id

    async def bot_sent_for(self, meeting_id: MeetingId) -> str | None:
        return None

    async def bot_phase(self, bot_id: str) -> BotStatus:
        return BotStatus(BotPhase.IN_CALL)

    async def leave(self, bot_id: str) -> None:
        pass

    async def send_chat(self, bot_id: str, message: str) -> None:
        pass


def meetings_with(
    session_factory: SessionFactory,
    bridge: Bridge,
    limits: JoinLimits,
    *,
    lifetimes: MeetingLifetimes | None = None,
) -> Meetings:
    materials = MeetingMaterials(
        MaterialRepository(session_factory), FakeKnowledgeBase(), NO_KEYTERMS, feed=Live[Change]()
    )
    return Meetings(
        MeetingRepository(session_factory),
        bridge,
        ingest_url_for=lambda token: f"wss://x/{token}",
        voice_page_url_for=lambda token: f"https://x/voice/{token}",
        contents=materials,
        lifetimes=lifetimes or MeetingLifetimes(),
        feed=Live[Change](),
        account_of=accounts(session_factory).get,
        join_limits=limits,
    )


async def an_owner(session_factory: SessionFactory) -> User:
    return await signed_in(
        session_factory, email=f"{uuid4().hex[:8]}@{uuid4().hex[:8]}.example.com", name="Asha"
    )


async def test_an_owner_past_the_meetings_at_once_is_refused_before_anything_is_stored_or_sent(
    session_factory: SessionFactory,
) -> None:
    bridge = Bridge()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=10, active=2))
    owner = await an_owner(session_factory)
    await meetings.join(owner, another_call())
    await meetings.join(owner, another_call())

    with pytest.raises(TooManyActiveMeetingsError) as refused:
        await meetings.join(owner, another_call())

    assert refused.value.limit == 2
    assert len(bridge.sent) == 2
    assert len(await meetings.visible_to(owner)) == 2


async def test_a_call_that_ends_or_a_meeting_deleted_frees_a_place(
    session_factory: SessionFactory,
) -> None:
    meetings = meetings_with(session_factory, Bridge(), JoinLimits(per_hour=10, active=2))
    repository = MeetingRepository(session_factory)
    owner = await an_owner(session_factory)
    ended = await meetings.join(owner, another_call())
    deleted = await meetings.join(owner, another_call())

    await repository.call_started(ended.id, datetime.now(UTC))
    await repository.agent_left(ended.id, datetime.now(UTC))
    await meetings.join(owner, another_call())
    await meetings.delete(owner, deleted.id)
    await meetings.join(owner, another_call())

    assert await repository.active_count(owner.id) == 2


async def test_an_owner_past_the_joins_an_hour_is_refused_but_an_agent_never_sent_costs_nothing(
    session_factory: SessionFactory,
) -> None:
    bridge = Bridge()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=2, active=10))
    owner = await an_owner(session_factory)
    await meetings.join(owner, another_call())
    bridge.failing = True
    for _ in range(3):
        with pytest.raises(RuntimeError, match="Recall is down"):
            await meetings.join(owner, another_call())
    bridge.failing = False
    await meetings.join(owner, another_call())

    with pytest.raises(TooManyJoinsError) as refused:
        await meetings.join(owner, another_call())

    assert 3_500 < refused.value.retry_after_s <= 3_600
    assert len(bridge.sent) == 2


async def test_one_owners_limit_leaves_another_owner_free_to_join(
    session_factory: SessionFactory,
) -> None:
    meetings = meetings_with(session_factory, Bridge(), JoinLimits(per_hour=1, active=1))
    first, second = await an_owner(session_factory), await an_owner(session_factory)
    await meetings.join(first, another_call())

    with pytest.raises(TooManyActiveMeetingsError):
        await meetings.join(first, another_call())
    await meetings.join(second, another_call())


async def test_joins_at_the_same_moment_cannot_both_take_the_last_place(
    session_factory: SessionFactory,
) -> None:
    bridge = Bridge(delay_s=0.05)
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=10, active=1))
    owner = await an_owner(session_factory)
    outcomes: list[str] = []

    async def attempt() -> None:
        try:
            await meetings.join(owner, another_call())
            outcomes.append("joined")
        except TooManyActiveMeetingsError:
            outcomes.append("refused")

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(attempt)

    assert sorted(outcomes) == ["joined", "refused", "refused"]
    assert len(bridge.sent) == 1


async def test_a_join_arriving_while_another_waits_its_turn_still_waits(
    session_factory: SessionFactory,
) -> None:
    """The first join hands its turn to the second; a third arriving then must queue behind it,
    not find the turn free and pass the count alongside it."""
    bridge = Bridge(delay_s=0.05)
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=10, active=2))
    owner = await an_owner(session_factory)
    outcomes: list[str] = []
    first_done = anyio.Event()

    async def attempt(done: anyio.Event | None = None) -> None:
        try:
            await meetings.join(owner, another_call())
            outcomes.append("joined")
        except TooManyActiveMeetingsError:
            outcomes.append("refused")
        if done is not None:
            done.set()

    async with anyio.create_task_group() as group:
        group.start_soon(attempt, first_done)
        await anyio.sleep(0.01)
        group.start_soon(attempt)
        await first_done.wait()
        group.start_soon(attempt)

    assert sorted(outcomes) == ["joined", "joined", "refused"]
    assert len(bridge.sent) == 2
