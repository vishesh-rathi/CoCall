"""Meetings in the Trash: purged for good after seven days, with Materials' files and an audit
record; and every listener hears once of each call that ends."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import anyio
import pytest
from sqlalchemy import text

from app.accounts import User
from app.bridge import BotPhase, BotStatus
from app.core.db import SessionFactory
from app.core.lifetimes import MeetingLifetimes
from app.materials import MaterialId, MaterialRepository, MeetingMaterials
from app.meetings import MeetingNotFoundError, MeetingRepository, Meetings, Platform
from app.transcript.live import Change, Live
from app.transcript.model import MeetingId
from tests.conftest import create_meeting
from tests.fakes.accounts import accounts, signed_in
from tests.llm.scripted_model import NO_KEYTERMS
from tests.materials.fake_knowledge_base import FakeKnowledgeBase


class Bridge:
    phase = BotPhase.LEFT

    async def create_bot(
        self,
        *,
        meeting_id: MeetingId,
        meeting_url: str,
        ingest_url: str,
        disclosure_notice: str,
        voice_page_url: str | None = None,
    ) -> str:
        return "bot-1"

    async def bot_sent_for(self, meeting_id: MeetingId) -> str | None:
        return None

    async def bot_phase(self, bot_id: str) -> BotStatus:
        return BotStatus(self.phase)

    async def leave(self, bot_id: str) -> None:
        pass

    async def send_chat(self, bot_id: str, message: str) -> None:
        pass


def services(
    session_factory: SessionFactory,
) -> tuple[Meetings, MeetingMaterials, FakeKnowledgeBase, list[MeetingId]]:
    knowledge_base = FakeKnowledgeBase()
    materials = MeetingMaterials(
        MaterialRepository(session_factory), knowledge_base, NO_KEYTERMS, feed=Live[Change]()
    )
    over: list[MeetingId] = []

    async def on_over(meeting_id: MeetingId) -> None:
        over.append(meeting_id)

    lifetimes = MeetingLifetimes()
    lifetimes.when_over(on_over)
    meetings = Meetings(
        MeetingRepository(session_factory),
        Bridge(),
        ingest_url_for=lambda token: f"wss://x/{token}",
        voice_page_url_for=lambda token: f"https://x/voice/{token}",
        contents=materials,
        lifetimes=lifetimes,
        feed=Live[Change](),
        account_of=accounts(session_factory).get,
    )
    return meetings, materials, knowledge_base, over


async def test_a_meeting_trashed_over_seven_days_ago_is_purged_with_its_files(
    session_factory: SessionFactory,
) -> None:
    meetings, materials, knowledge_base, _ = services(session_factory)
    owner = await signed_in(
        session_factory, email=f"{uuid4().hex[:8]}@{uuid4().hex[:8]}.example.com", name="Asha"
    )
    meeting = await MeetingRepository(session_factory).create(
        owner_id=owner.id,
        platform=Platform.ZOOM,
        url="https://zoom.us/j/1",
        ingest_token=uuid4().hex,
    )
    material = await materials.upload(meeting.id, filename="a.txt", content=b"x", uploaded_by="a@x")
    await meetings.delete(owner, meeting.id)
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE meetings SET deleted_at = :at WHERE id = :id"),
            {"at": datetime.now(UTC) - timedelta(days=8), "id": meeting.id},
        )

    await meetings.purge_expired()

    assert await MeetingRepository(session_factory).get(meeting.id, include_deleted=True) is None
    assert material.id not in knowledge_base.originals
    async with session_factory() as session:
        [record] = (
            await session.execute(
                text("SELECT kind, deleted_by FROM purges WHERE item_id = :id"), {"id": meeting.id}
            )
        ).all()
    assert tuple(record) == ("meeting", owner.email)


async def trashed_long_ago(
    session_factory: SessionFactory, meetings: Meetings, materials: MeetingMaterials
) -> tuple[User, MeetingId, MaterialId]:
    """A meeting with one Material, in the Trash for eight days: past its retention."""
    owner = await signed_in(
        session_factory, email=f"{uuid4().hex[:8]}@{uuid4().hex[:8]}.example.com", name="Asha"
    )
    meeting = await MeetingRepository(session_factory).create(
        owner_id=owner.id,
        platform=Platform.ZOOM,
        url="https://zoom.us/j/1",
        ingest_token=uuid4().hex,
    )
    material = await materials.upload(meeting.id, filename="a.txt", content=b"x", uploaded_by="a@x")
    await meetings.delete(owner, meeting.id)
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE meetings SET deleted_at = :at WHERE id = :id"),
            {"at": datetime.now(UTC) - timedelta(days=8), "id": meeting.id},
        )
    return owner, meeting.id, material.id


async def test_one_meeting_that_cant_be_purged_does_not_hold_up_the_others(
    session_factory: SessionFactory,
) -> None:
    meetings, materials, knowledge_base, _ = services(session_factory)
    _, stuck, stuck_material = await trashed_long_ago(session_factory, meetings, materials)
    _, purged, _ = await trashed_long_ago(session_factory, meetings, materials)
    knowledge_base.erase_failing_for.add(stuck_material)

    await meetings.purge_expired()

    repository = MeetingRepository(session_factory)
    assert await repository.get(purged, include_deleted=True) is None
    assert await repository.get(stuck, include_deleted=True) is not None  # tried again next round


async def test_a_meeting_past_its_seven_days_can_no_longer_be_restored(
    session_factory: SessionFactory,
) -> None:
    """Otherwise a restore while the hourly purge is erasing it would bring back a meeting that is
    then deleted from under its Owner."""
    meetings, materials, _, _ = services(session_factory)
    owner, meeting_id, _ = await trashed_long_ago(session_factory, meetings, materials)

    with pytest.raises(MeetingNotFoundError):
        await meetings.restore(owner, meeting_id)
    assert meeting_id not in [m.id for m in await meetings.trashed(owner)]


async def test_the_verifier_hears_once_that_a_call_ended(session_factory: SessionFactory) -> None:
    meetings, _, _, over = services(session_factory)
    repository = MeetingRepository(session_factory)
    meeting = await create_meeting(session_factory)
    await repository.agent_sent(meeting.id, "bot-1")
    await repository.call_started(meeting.id, datetime.now(UTC))

    async with anyio.create_task_group() as following:
        following.start_soon(meetings.follow_agents, 0.01)
        with anyio.fail_after(5):
            while meeting.id not in over:  # noqa: ASYNC110 - other meetings report too
                await anyio.sleep(0.01)
        await anyio.sleep(0.1)  # More rounds, which must not report it again.
        following.cancel_scope.cancel()

    assert over.count(meeting.id) == 1


async def test_a_meeting_deleted_mid_call_is_wound_down_once(
    session_factory: SessionFactory,
) -> None:
    meetings, _, _, over = services(session_factory)
    repository = MeetingRepository(session_factory)
    meeting = await create_meeting(session_factory)
    await repository.agent_sent(meeting.id, f"bot-{uuid4().hex}")
    await repository.call_started(meeting.id, datetime.now(UTC))
    owner = await accounts(session_factory).get(meeting.owner_id)
    assert owner is not None

    await meetings.delete(owner, meeting.id)
    await meetings.delete(owner, meeting.id, permanently=True)

    assert over == [meeting.id]
