"""An in-memory file store and a writer the test controls, for the Artifact pipeline."""

import threading
from collections.abc import Sequence
from dataclasses import dataclass, field

import anyio
import anyio.to_thread

from app.artifacts import Artifact, ArtifactFileError, ArtifactId, Revision, WrittenArtifact


@dataclass
class FakeArtifactFiles:
    failing: bool = False
    stored: dict[tuple[ArtifactId, int], bytes] = field(
        default_factory=dict[tuple[ArtifactId, int], bytes]
    )

    async def store(self, artifact_id: ArtifactId, number: int, content: bytes) -> None:
        if self.failing:
            raise ArtifactFileError("S3 refused")
        self.stored[artifact_id, number] = content

    async def url(self, artifact_id: ArtifactId, number: int, filename: str) -> str:
        if self.failing:
            raise ArtifactFileError("S3 refused")
        return f"https://files.example/artifacts/{artifact_id}/{number}/{filename}"

    async def erase(self, artifact_id: ArtifactId, numbers: Sequence[int]) -> None:
        if self.failing:
            raise ArtifactFileError("S3 refused")
        for number in numbers:
            self.stored.pop((artifact_id, number), None)


@dataclass
class FakeWriter:
    """Writes "Follow-up" at once, unless held (`hold`) until released from the test's thread."""

    failing: bool = False
    hangs: bool = False
    """Never finishes, as a model call that runs past every limit."""
    written: list[Artifact] = field(default_factory=list[Artifact])
    revisions: list[Revision | None] = field(default_factory=list[Revision | None])
    _released: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self) -> None:
        self._released.set()

    def hold(self) -> None:
        self._released.clear()

    def release(self) -> None:
        self._released.set()

    async def write(self, artifact: Artifact, revision: Revision | None = None) -> WrittenArtifact:
        if self.hangs:
            await anyio.sleep_forever()
        # Released from the test's thread, so waited for in a worker thread, not on the loop.
        await anyio.to_thread.run_sync(self._released.wait, abandon_on_cancel=True)
        if self.failing:
            raise RuntimeError("the model refused")
        self.written.append(artifact)
        self.revisions.append(revision)
        return WrittenArtifact(
            title="Follow-up",
            filename="call-follow-up.docx",
            content=b"docx bytes",
            unsupported_figures=2,
        )
