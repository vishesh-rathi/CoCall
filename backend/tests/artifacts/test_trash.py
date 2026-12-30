"""Artifacts past their seven days in the Trash are purged for good, files first, with a
content-free audit record (ADR 0014, ticket 44)."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import anyio
import pytest
from sqlalchemy import text

from app.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactNotFoundError,
    ArtifactRepository,
    ArtifactRequest,
    Artifacts,
    Length,
    Revision,
    Source,
    WrittenArtifact,
)
from app.artifacts.service import TOOK_TOO_LONG, ArtifactLimits
from app.core.db import SessionFactory
from app.meetings import MeetingRepository
from app.transcript.live import Change, Live
from tests.artifacts.fakes import FakeArtifactFiles, FakeWriter
from tests.conftest import create_meeting
from tests.fakes.accounts import signed_in

REQUEST = ArtifactRequest(
    ArtifactKind.DOCUMENT, "A recap", Length.SHORT, frozenset({Source.TRANSCRIPT})
)


async def ready(session_factory: SessionFactory, files: FakeArtifactFiles) -> Artifact:
    meeting = await create_meeting(session_factory)
    asha = await signed_in(session_factory, email="asha@example.com", name="Asha")
    repository = ArtifactRepository(session_factory)
    artifact = await repository.add(
        meeting.id, REQUEST, requested_by_id=asha.id, requested_by="Asha"
    )
    await repository.ready(artifact.id, 1, WrittenArtifact("Recap", "recap.docx", b"x"))
    await files.store(artifact.id, 1, b"x")
    return artifact


async def trashed_days_ago(session_factory: SessionFactory, artifact_id: UUID, days: int) -> None:
    await ArtifactRepository(session_factory).mark_deleted(artifact_id, by="asha@example.com")
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE artifacts SET deleted_at = :at WHERE id = :id"),
            {"at": datetime.now(UTC) - timedelta(days=days), "id": artifact_id},
        )


async def purge(
    session_factory: SessionFactory,
    files: FakeArtifactFiles,
    live: Live[Artifact | Change] | None = None,
) -> None:
    async with anyio.create_task_group() as background:
        await Artifacts(
            ArtifactRepository(session_factory),
            FakeWriter(),
            files,
            live or Live(),
            background,
            per_hour=5,
        ).purge_expired()


async def test_an_artifact_trashed_over_seven_days_ago_is_purged_with_an_audit_record(
    session_factory: SessionFactory,
) -> None:
    files = FakeArtifactFiles()
    old = await ready(session_factory, files)
    recent = await ready(session_factory, files)
    await trashed_days_ago(session_factory, old.id, 8)
    await trashed_days_ago(session_factory, recent.id, 2)

    await purge(session_factory, files)

    repository = ArtifactRepository(session_factory)
    assert await repository.get(old.meeting_id, old.id, include_deleted=True) is None
    assert await repository.get(recent.meeting_id, recent.id, include_deleted=True) is not None
    assert list(files.stored) == [(recent.id, 1)]
    async with session_factory() as session:
        records = (
            await session.execute(
                text("SELECT kind, deleted_by FROM purges WHERE item_id = :id"), {"id": old.id}
            )
        ).all()
    assert [tuple(r) for r in records] == [("artifact", "asha@example.com")]


async def test_panels_are_told_when_an_artifact_is_purged_by_itself(
    session_factory: SessionFactory,
) -> None:
    files = FakeArtifactFiles()
    artifact = await ready(session_factory, files)
    await trashed_days_ago(session_factory, artifact.id, 8)
    live = Live[Artifact | Change]()

    async with live.subscribe(artifact.meeting_id) as pushed:
        await purge(session_factory, files, live)
        with anyio.fail_after(1):
            assert await anext(pushed) is Change.ARTIFACTS


async def test_an_artifact_past_its_seven_days_can_no_longer_be_restored(
    session_factory: SessionFactory,
) -> None:
    files = FakeArtifactFiles()
    artifact = await ready(session_factory, files)
    await trashed_days_ago(session_factory, artifact.id, 8)

    restored = await ArtifactRepository(session_factory).restore(
        artifact.meeting_id, artifact.id, trashed_since=datetime.now(UTC) - timedelta(days=7)
    )

    assert restored is None


async def test_files_that_cant_be_erased_leave_the_artifact_for_the_next_round(
    session_factory: SessionFactory,
) -> None:
    files = FakeArtifactFiles()
    artifact = await ready(session_factory, files)
    await trashed_days_ago(session_factory, artifact.id, 8)
    files.failing = True

    await purge(session_factory, files)

    repository = ArtifactRepository(session_factory)
    assert await repository.get(artifact.meeting_id, artifact.id, include_deleted=True)


async def test_a_writer_finishing_after_meeting_purge_leaves_no_file(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    started, resume = anyio.Event(), anyio.Event()

    class PausedWriter:
        async def write(
            self, artifact: Artifact, revision: Revision | None = None
        ) -> WrittenArtifact:
            started.set()
            await resume.wait()
            return WrittenArtifact("Recap", "recap.docx", b"x")

    files = FakeArtifactFiles()
    async with anyio.create_task_group() as background:
        artifacts = Artifacts(
            ArtifactRepository(session_factory),
            PausedWriter(),
            files,
            Live(),
            background,
            per_hour=5,
        )
        await artifacts.request(
            meeting.id, REQUEST, requested_by_id=meeting.owner_id, requested_by="Asha"
        )
        await started.wait()
        await artifacts.erase_meeting(meeting.id)
        await MeetingRepository(session_factory).delete(meeting.id)
        resume.set()

    assert not files.stored


async def test_transcript_only_jobs_do_not_depend_on_material_availability(
    session_factory: SessionFactory,
) -> None:
    meeting = await create_meeting(session_factory)
    files = FakeArtifactFiles()

    async def unavailable(meeting_id: UUID) -> set[UUID]:
        raise OSError("Material list unavailable")

    async with anyio.create_task_group() as background:
        artifacts = Artifacts(
            ArtifactRepository(session_factory),
            FakeWriter(),
            files,
            Live(),
            background,
            per_hour=5,
            present_materials=unavailable,
        )
        await artifacts.request(
            meeting.id, REQUEST, requested_by_id=meeting.owner_id, requested_by="Asha"
        )

    assert len(files.stored) == 1
    [finished] = await ArtifactRepository(session_factory).of_meeting(meeting.id)
    assert finished.last_ready() is not None


async def test_a_revision_cannot_start_during_permanent_deletion(
    session_factory: SessionFactory,
) -> None:
    erasing, release = anyio.Event(), anyio.Event()

    class Files(FakeArtifactFiles):
        async def erase(self, artifact_id: UUID, numbers: Sequence[int]) -> None:
            erasing.set()
            await release.wait()
            await super().erase(artifact_id, numbers)

    files = Files()
    artifact = await ready(session_factory, files)
    writer = FakeWriter()
    async with anyio.create_task_group() as background:
        service = Artifacts(
            ArtifactRepository(session_factory), writer, files, Live(), background, per_hour=5
        )

        async def delete() -> None:
            await service.delete(
                artifact.meeting_id, artifact.id, by="asha@example.com", permanently=True
            )

        async def revise() -> None:
            with pytest.raises(ArtifactNotFoundError):
                await service.revise(
                    artifact.meeting_id, artifact.id, "Shorten", requested_by_id=uuid4()
                )

        background.start_soon(delete)
        await erasing.wait()
        background.start_soon(revise)
        await anyio.wait_all_tasks_blocked()
        release.set()

    assert not writer.written
    assert not files.stored


@pytest.mark.parametrize("commit", [False, True])
async def test_lost_ready_acknowledgement_never_strands_or_downgrades_a_version(
    session_factory: SessionFactory, commit: bool
) -> None:
    class Uncertain(ArtifactRepository):
        async def ready(self, artifact_id: UUID, number: int, written: WrittenArtifact) -> None:
            if commit:
                await super().ready(artifact_id, number, written)
            raise ConnectionError("database disconnected")

    repository = Uncertain(session_factory)
    meeting = await create_meeting(session_factory)
    live = Live[Artifact | Change]()
    async with live.subscribe(meeting.id) as pushed:
        async with anyio.create_task_group() as background:
            service = Artifacts(
                repository, FakeWriter(), FakeArtifactFiles(), live, background, per_hour=5
            )
            await service.request(
                meeting.id, REQUEST, requested_by_id=meeting.owner_id, requested_by="Asha"
            )

        [finished] = await repository.of_meeting(meeting.id)
        assert not finished.in_progress
        assert bool(finished.last_ready()) == commit
        with anyio.fail_after(1):
            updates = [await anext(pushed) for _ in range(3)]
        assert updates[-1] == finished


async def test_artifact_deadline_includes_waiting_on_storage(
    session_factory: SessionFactory,
) -> None:
    class Stalled(FakeArtifactFiles):
        async def store(self, artifact_id: UUID, number: int, content: bytes) -> None:
            await anyio.sleep_forever()

    meeting = await create_meeting(session_factory)
    repository = ArtifactRepository(session_factory)
    with anyio.fail_after(4):
        async with anyio.create_task_group() as background:
            service = Artifacts(
                repository,
                FakeWriter(),
                Stalled(),
                Live(),
                background,
                per_hour=5,
                limits=ArtifactLimits(write_timeout_s=0.5),
            )
            await service.request(
                meeting.id, REQUEST, requested_by_id=meeting.owner_id, requested_by="Asha"
            )
    [failed] = await repository.of_meeting(meeting.id)
    assert failed.latest.failure == TOOK_TOO_LONG


class _Unrecorded(ArtifactRepository):
    """The database is down when the write's outcome is to be recorded."""

    down = True

    async def ready(self, artifact_id: UUID, number: int, written: WrittenArtifact) -> None:
        raise ConnectionError

    async def failed(self, artifact_id: UUID, number: int, reason: str) -> None:
        if self.down:
            self.down = False
            raise ConnectionError
        await super().failed(artifact_id, number, reason)


async def unrecorded(session_factory: SessionFactory) -> tuple[Artifacts, Artifact]:
    """One Artifact whose write ended without its outcome being recorded."""
    meeting = await create_meeting(session_factory)
    asha = await signed_in(session_factory, email="asha@example.com", name="Asha")
    made: list[tuple[Artifacts, Artifact]] = []
    async with anyio.create_task_group() as background:
        artifacts = Artifacts(
            _Unrecorded(session_factory),
            FakeWriter(),
            FakeArtifactFiles(),
            Live(),
            background,
            per_hour=5,
        )
        artifact = await artifacts.request(
            meeting.id, REQUEST, requested_by_id=asha.id, requested_by="Asha"
        )
        made.append((artifacts, artifact))
    return made[0]


async def test_a_version_whose_outcome_couldnt_be_recorded_doesnt_block_its_artifact(
    session_factory: SessionFactory,
) -> None:
    artifacts, artifact = await unrecorded(session_factory)

    await artifacts.delete(artifact.meeting_id, artifact.id, by="asha@example.com")

    repository = ArtifactRepository(session_factory)
    assert await repository.get(artifact.meeting_id, artifact.id) is None
