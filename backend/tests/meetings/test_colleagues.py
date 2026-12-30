"""One Agent for a team: a colleague joining the same call shares the Meeting it is in, and
nobody else gets into it by knowing the link."""

from uuid import uuid4

import anyio
import pytest

from app.accounts import User
from app.bridge import BotPhase
from app.core.db import SessionFactory
from app.meetings import JoinLimits, Meetings, Role, role_of
from app.meetings.colleagues import are_colleagues
from tests.fakes.accounts import signed_in
from tests.meetings.test_agents_unaccounted_for import Recall
from tests.meetings.test_join_limits import another_call, meetings_with


@pytest.mark.parametrize(
    ("email", "other", "colleagues"),
    [
        ("asha@acme.com", "Ravi@ACME.com ", True),
        ("asha@acme.com", "ben@client.com", False),
        ("asha@acme.com", "ben@eu.acme.com", False),
        ("asha@acme.com", "ben@notacme.com", False),
        ("asha@gmail.com", "ben@gmail.com", False),
        ("asha@yahoo.co.in", "ben@yahoo.co.in", False),
        ("asha@rediffmail.com", "ben@rediffmail.com", False),
        ("asha@me.com", "ben@me.com", False),
    ],
)
def test_colleagues_share_a_work_domain_never_a_public_one(
    email: str, other: str, colleagues: bool
) -> None:
    assert are_colleagues(email, other) is colleagues


class Team:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory
        self.domain = f"{uuid4().hex[:10]}.example.com"

    async def member(self, name: str, *, domain: str | None = None) -> User:
        return await signed_in(
            self._session_factory,
            email=f"{uuid4().hex[:8]}@{domain or self.domain}",
            name=name,
        )


@pytest.fixture
def team(session_factory: SessionFactory) -> Team:
    return Team(session_factory)


@pytest.fixture
def bridge() -> Recall:
    return Recall()


@pytest.fixture
def meetings(session_factory: SessionFactory, bridge: Recall) -> Meetings:
    return meetings_with(session_factory, bridge, JoinLimits(per_hour=2, active=2))


async def test_a_colleague_joining_the_same_call_shares_its_meeting_as_a_delegate(
    team: Team, meetings: Meetings, bridge: Recall
) -> None:
    asha, ravi, call = await team.member("Asha"), await team.member("Ravi"), another_call()
    first = await meetings.join(asha, call)

    shared = await meetings.join(ravi, f"{call}?authuser=1")

    assert shared.id == first.id
    assert (role_of(asha, shared), role_of(ravi, shared)) == (Role.OWNER, Role.DELEGATE)
    assert [m.id for m in await meetings.visible_to(ravi)] == [first.id]
    assert len(bridge.sent) == 1
    for _ in range(2):  # It cost none of Ravi's own two joins an hour.
        await meetings.join(ravi, another_call())


async def test_two_colleagues_joining_at_once_send_one_agent(
    team: Team, session_factory: SessionFactory
) -> None:
    bridge = Recall(delay_s=0.05)
    meetings = meetings_with(session_factory, bridge, JoinLimits())
    call = another_call()
    joined: list[object] = []

    async def join(user: User) -> None:
        joined.append((await meetings.join(user, call)).id)

    async with anyio.create_task_group() as joins:
        for name in ("Asha", "Ravi", "Neha"):
            joins.start_soon(join, await team.member(name))

    assert len(joined) == 3
    assert len(set(joined)) == len(bridge.sent) == 1


async def test_someone_from_another_company_sends_their_own_agent_and_sees_nothing(
    team: Team, meetings: Meetings, bridge: Recall
) -> None:
    asha, call = await team.member("Asha"), another_call()
    client = await team.member("Ben", domain="client.example.org")
    first = await meetings.join(asha, call)

    theirs = await meetings.join(client, call)

    assert theirs.id != first.id
    assert role_of(client, first) is None
    assert [m.id for m in await meetings.visible_to(client)] == [theirs.id]
    assert len(bridge.sent) == 2


async def test_a_delegate_from_elsewhere_gets_the_meeting_they_were_given(
    team: Team, meetings: Meetings, bridge: Recall
) -> None:
    asha, call = await team.member("Asha"), another_call()
    partner = await team.member("Ben", domain="partner.example.org")
    first = await meetings.join(asha, call)
    await meetings.add_delegate(asha, first.id, partner.email)

    assert (await meetings.join(partner, call)).id == first.id
    assert len(bridge.sent) == 1


async def test_a_colleague_the_owner_removed_isnt_let_back_in_by_the_link(
    team: Team, meetings: Meetings
) -> None:
    asha, ravi, call = await team.member("Asha"), await team.member("Ravi"), another_call()
    first = await meetings.join(asha, call)
    await meetings.join(ravi, call)
    await meetings.remove_delegate(asha, first.id, ravi.email)

    own = await meetings.join(ravi, call)

    assert own.id != first.id
    assert [m.id for m in await meetings.visible_to(ravi)] == [own.id]
    again = await meetings.add_delegate(asha, first.id, ravi.email)
    assert role_of(ravi, again) is Role.DELEGATE


async def test_a_colleague_sends_a_new_agent_once_the_first_left_or_hears_nothing(
    team: Team, meetings: Meetings, bridge: Recall
) -> None:
    asha, ravi, neha = [await team.member(name) for name in ("Asha", "Ravi", "Neha")]
    call = another_call()
    first = await meetings.join(asha, call)
    assert first.bot_id is not None
    bridge.phases[first.bot_id] = BotPhase.LEFT  # Not yet noticed by a poll.

    second = await meetings.join(ravi, call)
    assert second.id != first.id
    assert second.bot_id is not None

    bridge.phases[second.bot_id] = BotPhase.IN_CALL
    meetings.heard_through(lambda meeting_id, _: meeting_id != second.id)
    third = await meetings.join(neha, call)
    assert third.id not in {first.id, second.id}
