"""Artifacts requested from the Panel by the Owner or a Delegate, written in the background
(ADR 0019).

One Artifact is in progress per meeting at a time, and each person may request a few an hour
across meetings, Revisions included, so requests can't multiply what the model costs. A
Revision is a new, immutable Version written from the one before (at most `MAX_VERSIONS`).
Artifacts go to the Trash and are purged as Materials and meetings are (ADR 0014).
"""

import dataclasses
import logging
from collections.abc import Awaitable, Callable, Generator, Sequence, Set
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

import anyio
import anyio.abc

from app.artifacts.model import (
    Artifact,
    ArtifactFiles,
    ArtifactId,
    ArtifactRequest,
    ArtifactWriter,
    ArtifactWriteRefusedError,
    Outline,
    VersionStatus,
)
from app.artifacts.outline import read_outline
from app.artifacts.repository import ArtifactRepository
from app.core import tracing
from app.core.audit import retained_since
from app.core.background import in_background
from app.core.locks import meeting_files
from app.core.rate_limit import RateLimitedError, RateLimiter
from app.transcript.live import Change, Publisher
from app.transcript.model import MeetingId

log = logging.getLogger(__name__)

_HOUR_S = 3_600.0


INTERRUPTED = "Interrupted, please try again."
TOOK_TOO_LONG = "This took too long to write. Please try again."
COULD_NOT_WRITE = "CoCall couldn't write this one. Please try again."

MAX_VERSIONS = 10
"""Versions per Artifact, the first included: past it, a fresh request starts over."""

type PresentMaterials = Callable[[MeetingId], Awaitable[Set[UUID]]]
"""The meeting's Materials that aren't deleted: a Version citing any other drew on a removed
one."""


@dataclass(frozen=True, slots=True)
class ArtifactLimits:
    write_timeout_s: float = 600.0
    """Long enough for a medium sheet written at the model's full output, so the clock never
    cuts short what the sources support; still frees the meeting if the provider hangs."""
    outlines_per_hour: int = 30
    """Outlines read for one person: each takes a turn in the sandbox uploads share."""

    def __post_init__(self) -> None:
        if self.outlines_per_hour < 1:
            raise ValueError("outlines_per_hour must be positive")
        if self.write_timeout_s <= 0:
            raise ValueError("write_timeout_s must be positive")


DEFAULT_ARTIFACT_LIMITS = ArtifactLimits()


class ArtifactInProgressError(RuntimeError):
    """Another Artifact is being written for this meeting."""


class ArtifactNotFoundError(LookupError):
    """No such Artifact or Version in this meeting, or its file isn't ready."""


class TooManyVersionsError(ValueError):
    """The Artifact already has `MAX_VERSIONS` Versions."""


class NothingToReviseError(ValueError):
    """The Artifact has no Ready Version to start a Revision from."""


class TooManyOutlinesError(RateLimitedError):
    """More Outlines read for one person in an hour than anyone needs."""


class ArtifactRateLimitedError(RateLimitedError):
    """More Artifacts asked for by one person in an hour than `per_hour`."""


class Artifacts:
    def __init__(
        self,
        repository: ArtifactRepository,
        writer: ArtifactWriter,
        files: ArtifactFiles,
        feed: Publisher[Artifact | Change],
        background: anyio.abc.TaskGroup,
        *,
        per_hour: int,
        limits: ArtifactLimits = DEFAULT_ARTIFACT_LIMITS,
        present_materials: PresentMaterials | None = None,
    ) -> None:
        """Without `present_materials`, no Version is marked as drawing on a removed Material."""
        self._repository = repository
        self._present_materials = present_materials
        self._writer = writer
        self._files = files
        self._feed = feed
        self._background = background
        self._per_person = RateLimiter(per_hour, _HOUR_S)
        self._outlines = RateLimiter(limits.outlines_per_hour, _HOUR_S)
        self._limits = limits
        # In this process only, like every limit: a restart fails whatever was in progress.
        self._busy: set[MeetingId] = set()

    async def of_meeting(self, meeting_id: MeetingId) -> Sequence[Artifact]:
        """Every Artifact of the meeting, newest first: shared by the Owner and all Delegates.
        Those in the Trash are left out."""
        return await self._marked(meeting_id, await self._repository.of_meeting(meeting_id))

    async def read_outline(self, person_id: UUID, filename: str, content: bytes) -> Outline:
        """The Outline in a file they uploaded, kept nowhere. Raises TooManyOutlinesError, or
        UnreadableOutlineError worded for them."""
        if not self._outlines.try_acquire(person_id):
            raise TooManyOutlinesError("Too many Outlines", self._outlines.retry_after(person_id))
        return await read_outline(filename, content)

    async def request(
        self,
        meeting_id: MeetingId,
        request: ArtifactRequest,
        *,
        requested_by_id: UUID,
        requested_by: str,
    ) -> Artifact:
        """Queue the Artifact and start writing it in the background.

        Raises ArtifactInProgressError while the meeting has one in
        progress, ArtifactRateLimitedError past the person's hourly limit, and MeetingGoneError
        if the meeting was deleted meanwhile.
        """
        with self._claimed(meeting_id, requested_by_id):
            artifact = await self._repository.add(
                meeting_id, request, requested_by_id=requested_by_id, requested_by=requested_by
            )
        return await self._start(artifact)

    async def revise(
        self,
        meeting_id: MeetingId,
        artifact_id: ArtifactId,
        change: str,
        *,
        requested_by_id: UUID,
    ) -> Artifact:
        """Queue the Artifact's next Version, rewritten from its latest Ready one to make
        `change`, and start writing it in the background.

        Raises ArtifactNotFoundError, NothingToReviseError, TooManyVersionsError, and as
        `request` does, ArtifactInProgressError, ArtifactRateLimitedError and MeetingGoneError.
        """
        async with meeting_files.for_key(meeting_id):
            artifact = await self._repository.get(meeting_id, artifact_id)
            if artifact is None:
                raise ArtifactNotFoundError(artifact_id)
            artifact = await self._settled(artifact)
            if meeting_id in self._busy or artifact.in_progress:
                raise ArtifactInProgressError(meeting_id)
            if len(artifact.versions) >= MAX_VERSIONS:
                raise TooManyVersionsError(artifact_id)
            if artifact.last_ready() is None:
                raise NothingToReviseError(artifact_id)
            with self._claimed(meeting_id, requested_by_id):
                revised = await self._repository.add_revision(meeting_id, artifact_id, change)
        return await self._start(revised)

    @contextmanager
    def _claimed(self, meeting_id: MeetingId, person: UUID) -> Generator[None]:
        """The meeting's one place in progress, and one of the person's for the hour; claimed
        before the first await, so two requests at once can't both pass. The place is kept for
        the write to free, unless the body fails to queue one."""
        if meeting_id in self._busy:
            raise ArtifactInProgressError(meeting_id)
        if not self._per_person.try_acquire(person):
            raise ArtifactRateLimitedError(
                "Too many Artifacts", self._per_person.retry_after(person)
            )
        self._busy.add(meeting_id)
        try:
            yield
        except BaseException:
            self._busy.discard(meeting_id)
            raise

    async def _settled(self, artifact: Artifact) -> Artifact:
        """`artifact`, a Version still in progress that nothing here is writing marked Failed: its
        outcome couldn't be recorded, as while the database was down."""
        if not artifact.in_progress or artifact.meeting_id in self._busy:
            return artifact
        await self._repository.failed(artifact.id, artifact.latest.number, INTERRUPTED)
        found = await self._repository.get(artifact.meeting_id, artifact.id, include_deleted=True)
        return found or artifact

    async def _start(self, artifact: Artifact) -> Artifact:
        try:
            marked = await self._mark(artifact)
            self._feed.publish(artifact.meeting_id, marked)
            return marked
        finally:
            # The queue entry is committed even if the requester disconnects.
            in_background(self._background, self._write, artifact)

    async def file_url(self, meeting_id: MeetingId, artifact_id: ArtifactId, number: int) -> str:
        """A short-lived link to a Ready Version's file. Raises ArtifactNotFoundError."""
        artifact = await self._repository.get(meeting_id, artifact_id)
        version = artifact.version(number) if artifact else None
        if version is None or version.status is not VersionStatus.READY or not version.filename:
            raise ArtifactNotFoundError(artifact_id)
        return await self._files.url(artifact_id, number, version.filename)

    # The Trash (ADR 0014).

    async def delete(
        self, meeting_id: MeetingId, artifact_id: ArtifactId, *, by: str, permanently: bool = False
    ) -> None:
        """Every Version to the Trash, or purged now, `permanently` (one in the Trash too).
        Raises ArtifactNotFoundError, and ArtifactInProgressError while a Version is written.
        """
        async with meeting_files.for_key(meeting_id):
            artifact = await self._repository.get(
                meeting_id, artifact_id, include_deleted=permanently
            )
            if artifact is None:
                raise ArtifactNotFoundError(artifact_id)
            artifact = await self._settled(artifact)
            if artifact.in_progress:
                raise ArtifactInProgressError(meeting_id)
            if permanently:
                await self._purge(artifact, by=by)
            else:
                await self._repository.mark_deleted(artifact_id, by=by)
                self._feed.publish(meeting_id, Change.ARTIFACTS)

    async def trashed(self, meeting_id: MeetingId) -> Sequence[Artifact]:
        """What can still be restored, most recently deleted first."""
        return await self._repository.trashed(meeting_id, since=retained_since())

    async def restore(self, meeting_id: MeetingId, artifact_id: ArtifactId) -> Artifact:
        """Raises ArtifactNotFoundError if it isn't in the Trash or is past its retention."""
        async with meeting_files.for_key(meeting_id):
            restored = await self._repository.restore(
                meeting_id, artifact_id, trashed_since=retained_since()
            )
        if restored is None:
            raise ArtifactNotFoundError(artifact_id)
        self._feed.publish(meeting_id, Change.ARTIFACTS)
        return await self._mark(restored)

    async def purge_expired(self) -> None:
        """Each Artifact past its retention purged on its own: one that fails is tried again
        next round, and holds up none of the others."""
        for artifact in await self._repository.expired(retained_since()):
            try:
                async with meeting_files.for_key(artifact.meeting_id):
                    await self._purge(artifact, by=None)
            except Exception:
                log.exception("Couldn't purge Artifact %s; trying again next round", artifact.id)

    async def withdraw_meeting(self, meeting_id: MeetingId) -> None:
        """Nothing to do: a meeting in the Trash shows nobody its Artifacts."""

    async def restore_meeting(self, meeting_id: MeetingId) -> None:
        """Nothing to do: its Artifacts come back with it as they were."""

    async def erase_meeting(self, meeting_id: MeetingId) -> None:
        """A purged meeting's Artifact files, for good; their rows go with the meeting's."""
        for artifact in await self._repository.every(meeting_id):
            await self._files.erase(artifact.id, [v.number for v in artifact.versions])

    async def _purge(self, artifact: Artifact, *, by: str | None) -> None:
        # Files first, so a failure leaves the rows to purge again next round.
        await self._files.erase(artifact.id, [v.number for v in artifact.versions])
        await self._repository.remove(artifact.id, by=by)
        self._feed.publish(artifact.meeting_id, Change.ARTIFACTS)

    # Drawing on removed Materials (ADR 0019).

    async def _marked(self, meeting_id: MeetingId, artifacts: Sequence[Artifact]) -> list[Artifact]:
        if self._present_materials is None or not any(
            version.cited_materials for artifact in artifacts for version in artifact.versions
        ):
            return list(artifacts)
        present = await self._present_materials(meeting_id)
        return [_marked(artifact, present) for artifact in artifacts]

    async def _mark(self, artifact: Artifact) -> Artifact:
        [marked] = await self._marked(artifact.meeting_id, [artifact])
        return marked

    async def fail_interrupted(self) -> None:
        """At startup: whatever was being written when the process stopped never will be."""
        if count := await self._repository.fail_in_progress(INTERRUPTED):
            log.warning("Marked %d interrupted Artifact versions as failed", count)

    async def _write(self, artifact: Artifact) -> None:
        number = artifact.latest.number
        try:
            if failure := await self._attempt(artifact, number):
                await self._repository.failed(artifact.id, number, failure)
        finally:
            # Free before the final push, so a Panel seeing Ready may ask for the next at once.
            self._busy.discard(artifact.meeting_id)
        await self._publish(artifact)

    async def _attempt(self, artifact: Artifact, number: int) -> str | None:
        """Write and store the file, and mark the Version Ready; otherwise, why it failed."""
        try:
            with anyio.fail_after(self._limits.write_timeout_s):
                await self._repository.writing(artifact.id, number)
                await self._publish(artifact)
                await self._generate(artifact, number)
            return None
        except TimeoutError:
            log.warning("Artifact %s took too long to write", artifact.id)
            return TOOK_TOO_LONG
        except ArtifactWriteRefusedError as refused:
            log.info("Artifact %s wasn't written: %s", artifact.id, refused)
            return str(refused)
        except Exception:
            log.exception("Couldn't write Artifact %s", artifact.id)
            return COULD_NOT_WRITE

    async def _generate(self, artifact: Artifact, number: int) -> None:
        revision = await self._repository.revision(artifact)
        if artifact.latest.change is not None and revision is None:
            raise ArtifactWriteRefusedError(COULD_NOT_WRITE)
        with tracing.operation(
            "write-artifact",
            meeting_id=artifact.meeting_id,
            input=artifact.request.request,
            metadata={
                "kind": artifact.request.kind.value,
                "version": number,
                "revision": revision is not None,
            },
        ):
            written = await self._writer.write(artifact, revision)
        async with meeting_files.for_key(artifact.meeting_id):
            if not await self._repository.exists(artifact.id):
                return  # Purged while the model was writing.
            await self._files.store(artifact.id, number, written.content)
        await self._repository.ready(artifact.id, number, written)

    async def _publish(self, artifact: Artifact) -> None:
        try:
            current = await self._repository.get(artifact.meeting_id, artifact.id)
            if current is not None:
                self._feed.publish(artifact.meeting_id, await self._mark(current))
        except Exception:
            # A failed status notification must not strand the Version in Writing.
            log.exception("Couldn't publish Artifact %s", artifact.id)


def _marked(artifact: Artifact, present: Set[UUID]) -> Artifact:
    versions = tuple(
        dataclasses.replace(
            version, drew_on_removed_material=not version.cited_materials <= present
        )
        for version in artifact.versions
    )
    return dataclasses.replace(artifact, versions=versions)
