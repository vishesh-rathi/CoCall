"""Recording the Agent sent: a meeting never stays Created when the record fails, and a status
the call already reported isn't undone by the record arriving late."""

from datetime import UTC, datetime
from uuid import uuid4

import anyio
import pytest

from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes, Mute
from app.materials import MaterialRepository, MeetingMaterials
from app.meetings import (
    JoinLimits,
    Meeting,
    MeetingOverError,
    MeetingRepository,
    Meetings,
    MeetingStatus,
)
from app.transcript.live import Change, Live
from app.transcript.model import MeetingId
from tests.conftest import create_meeting
from tests.fakes.accounts import accounts
from tests.llm.scripted_model import NO_KEYTERMS
from tests.materials.fake_knowledge_base import FakeKnowledgeBase
from tests.meetings.test_join_limits import MEET, Bridge, an_owner, meetings_with


class LeavingBridge(Bridge):
    def __init__(self) -> None:
        super().__init__()
        self.left: list[str] = []

    async def leave(self, bot_id: str) -> None:
        self.left.append(bot_id)


class UnrecordableRepository(MeetingRepository):
    async def agent_sent(self, meeting_id: MeetingId, bot_id: str) -> Meeting:
        raise ConnectionError("database went away")


async def test_a_meeting_whose_agent_couldnt_be_recorded_is_failed_and_the_agent_recalled(
    session_factory: SessionFactory,
) -> None:
    bridge = LeavingBridge()
    meetings = Meetings(
        UnrecordableRepository(session_factory),
        bridge,
        ingest_url_for=lambda token: f"wss://x/{token}",
        voice_page_url_for=lambda token: f"https://x/voice/{token}",
        contents=MeetingMaterials(
            MaterialRepository(session_factory),
            FakeKnowledgeBase(),
            NO_KEYTERMS,
            feed=Live[Change](),
        ),
        lifetimes=MeetingLifetimes(),
        feed=Live[Change](),
        account_of=accounts(session_factory).get,
        join_limits=JoinLimits(per_hour=10, active=2),
    )
    owner = await an_owner(session_factory)

    with pytest.raises(ConnectionError):
        await meetings.join(owner, MEET)

    [meeting] = await meetings.visible_to(owner)
    assert meeting.status is MeetingStatus.FAILED
    assert bridge.left == bridge.sent


@pytest.mark.parametrize(
    "reported", [MeetingStatus.IN_CALL, MeetingStatus.ENDED, MeetingStatus.FAILED]
)
async def test_recording_the_agent_sent_never_undoes_a_status_already_reported(
    session_factory: SessionFactory, reported: MeetingStatus
) -> None:
    repository = MeetingRepository(session_factory)
    meeting = await create_meeting(session_factory)
    now = datetime.now(UTC)
    if reported is MeetingStatus.FAILED:
        await repository.agent_failed(meeting.id, now)
    else:
        await repository.call_started(meeting.id, now)
        if reported is MeetingStatus.ENDED:
            await repository.agent_left(meeting.id, now)

    bot_id = f"bot-{uuid4().hex}"

    recorded = await repository.agent_sent(meeting.id, bot_id)

    assert (recorded.status, recorded.bot_id) == (reported, bot_id)


async def test_deleting_during_join_recalls_the_agent_and_restores_a_closed_meeting(
    session_factory: SessionFactory,
) -> None:
    sent, release = anyio.Event(), anyio.Event()

    class Joining(LeavingBridge):
        async def create_bot(self, **kwargs: object) -> str:
            sent.set()
            await release.wait()
            self.sent.append("joining")
            return "joining"

    owner = await an_owner(session_factory)
    bridge = Joining()
    meetings = meetings_with(session_factory, bridge, JoinLimits(per_hour=10, active=2))
    async with anyio.create_task_group() as group:
        group.start_soon(meetings.join, owner, MEET)
        await sent.wait()
        [meeting] = await meetings.visible_to(owner)
        group.start_soon(meetings.delete, owner, meeting.id)
        await anyio.wait_all_tasks_blocked()
        release.set()
    assert bridge.left == bridge.sent
    [deleted] = await meetings.trashed(owner)
    restored = await meetings.restore(owner, deleted.id)
    assert restored.status.over and restored.ended_at is not None


async def test_a_mute_cannot_commit_after_status_poll_ends_the_call(
    session_factory: SessionFactory,
) -> None:
    owner = await an_owner(session_factory)
    meetings = meetings_with(session_factory, LeavingBridge(), JoinLimits(per_hour=10, active=2))
    meeting = await meetings.join(owner, MEET)
    repository = MeetingRepository(session_factory)
    assert await repository.agent_left(meeting.id, datetime.now(UTC))
    with pytest.raises(MeetingOverError):
        await meetings.mute(meeting.id, Mute.VOICE, True)
    current = await repository.get(meeting.id)
    assert current is not None and not current.voice_muted


async def test_a_mute_is_in_effect_at_once_and_again_after_a_restart(
    session_factory: SessionFactory,
) -> None:
    owner = await an_owner(session_factory)
    lifetimes, restarted = MeetingLifetimes(), MeetingLifetimes()
    limits = JoinLimits(per_hour=10, active=2)
    meetings = meetings_with(session_factory, LeavingBridge(), limits, lifetimes=lifetimes)
    meeting = await meetings.join(owner, MEET)
    told: list[tuple[MeetingId, bool]] = []

    async def hear(meeting_id: MeetingId, muted: bool) -> None:
        told.append((meeting_id, muted))

    meetings.when_voice_muted(hear)
    await meetings.mute(meeting.id, Mute.VOICE, True)
    await meetings.mute(meeting.id, Mute.CHAT, True)

    assert lifetimes.is_muted(meeting.id, Mute.VOICE)
    assert lifetimes.is_muted(meeting.id, Mute.CHAT)
    assert told == [(meeting.id, True)]

    after = meetings_with(session_factory, LeavingBridge(), limits, lifetimes=restarted)
    after.when_voice_muted(hear)
    await after.restore_mutes()

    assert restarted.is_muted(meeting.id, Mute.VOICE)
    assert restarted.is_muted(meeting.id, Mute.CHAT)
    assert (meeting.id, True) in told[1:]
