"""What a Version is written from: the requester's ticked sources, the whole Transcript up to the
request and passages retrieved for it (ADR 0019).

Internal Materials are searched only when ticked: otherwise the search is for the meeting's
audience, which only ever returns Shareable Materials.

A Revision rewrites the Version it revises as a whole, from the passages that Version drew on,
retrieved afresh if any of their Materials has since been deleted or may no longer be drawn on.
"""

from collections.abc import Callable, Sequence, Set
from dataclasses import dataclass
from datetime import datetime
from xml.sax.saxutils import quoteattr

import anyio

from app.artifacts.blocks import Block, passage_id
from app.artifacts.drafting import Checker, Draft, plain
from app.artifacts.figures import KnownFigures
from app.artifacts.model import Artifact, ArtifactWriteRefusedError, Revision, Source
from app.core.ist import IST, format_ist
from app.llm import untrusted
from app.materials import Audience, Material, MaterialId, MeetingMaterials, Passage, Sharing
from app.transcript.agent_name import bare_name
from app.transcript.model import Utterance
from app.transcript.repository import TranscriptRepository

NOTHING_TO_WRITE_FROM = (
    "There's nothing to write from yet: nothing has been said and no Materials match. "
    "Tick another source or try again later."
)


REBUILD = """
A previous source is no longer available. Rebuild the complete version from the supplied
sources and original request, applying <change> wherever the available evidence permits.
"""


def still_reading(filenames: Sequence[str]) -> str:
    named = ", ".join(f"“{name}”" for name in filenames)
    ready = "it's" if len(filenames) == 1 else "they're"
    return f"CoCall is still reading {named}. Please ask again once {ready} ready in Materials."


@dataclass(frozen=True, slots=True)
class SourceLimits:
    passages: int = 100
    """Passages retrieved from the ticked Materials: all the Knowledge Base returns for one
    search (Bedrock's most), so an Artifact draws on everything relevant a meeting's Materials
    hold."""
    materials_wait_s: float = 90.0
    """How long a request waits for ticked Materials still being indexed or screened: most files
    take less, and one that takes longer is named in the file as left out."""
    materials_poll_s: float = 2.0


DEFAULT_SOURCE_LIMITS = SourceLimits()


class SourceGatherer:
    def __init__(
        self,
        transcripts: TranscriptRepository,
        materials: MeetingMaterials,
        limits: SourceLimits = DEFAULT_SOURCE_LIMITS,
    ) -> None:
        self._transcripts = transcripts
        self._materials = materials
        self._limits = limits

    async def gather(
        self,
        artifact: Artifact,
        revision: Revision | None,
        as_json: Callable[[str, str, Sequence[Block]], str],
        *,
        meeting: str = "",
    ) -> "Writing":
        """What a Version is written from, the one it revises shown `as_json`. Raises
        ArtifactWriteRefusedError with nothing to write from, KnowledgeBaseError if the Materials
        can't be searched.

        When a source is no longer allowed, even the old title can restate it: the Version is
        rebuilt from eligible sources without showing any of the previous one."""
        until = revision.requested_at if revision else artifact.created_at
        said = await self._said(artifact, until=until)
        passages = list(revision.passages) if revision else []
        removed = bool(passages) and not {p.material_id for p in passages} <= await self._allowed(
            artifact
        )
        left_out: tuple[str, ...] = ()
        if not passages or removed:
            left_out = await self._once_read(artifact)
            passages = await self._passages(artifact, _query(artifact, revision))
        if not said and not passages:
            raise ArtifactWriteRefusedError(
                still_reading(left_out) if left_out else NOTHING_TO_WRITE_FROM
            )
        current = None
        if revision and not removed:
            revised = artifact.version(revision.revises)
            current = as_json((revised and revised.title) or "", "", revision.blocks)
        return Writing(artifact, meeting, said, passages, revision, current, left_out)

    async def _said(self, artifact: Artifact, *, until: datetime) -> list[Utterance]:
        if Source.TRANSCRIPT not in artifact.request.sources:
            return []
        transcript = await self._transcripts.transcript(artifact.meeting_id)
        return [u for u in transcript.utterances if u.started_at <= until]

    async def _allowed(self, artifact: Artifact) -> Set[MaterialId]:
        """The Materials the Artifact may draw on now: present, and of a sharing ticked."""
        return {
            m.id
            for m in await self._materials.of_meeting(artifact.meeting_id)
            if _ticked(artifact, m)
        }

    async def _once_read(self, artifact: Artifact) -> tuple[str, ...]:
        """Wait, within `materials_wait_s`, for the ticked Materials still being indexed or
        screened; the names of those it stopped waiting for."""
        until = anyio.current_time() + self._limits.materials_wait_s
        while True:
            being_read = await self._being_read(artifact)
            if not being_read or anyio.current_time() >= until:
                return being_read
            await anyio.sleep(self._limits.materials_poll_s)

    async def _being_read(self, artifact: Artifact) -> tuple[str, ...]:
        audience = _audience(artifact)
        if audience is None:
            return ()
        return tuple(
            m.filename
            for m in await self._materials.going_in(artifact.meeting_id, audience)
            if _ticked(artifact, m) and not m.visible_to(audience)
        )

    async def _passages(self, artifact: Artifact, query: str) -> list[Passage]:
        audience = _audience(artifact)
        if audience is None:
            return []
        # Only the ticked ones, so no other Material takes a place among the passages.
        ticked = [
            m for m in await self._materials.of_meeting(artifact.meeting_id) if _ticked(artifact, m)
        ]
        return await self._materials.search(
            artifact.meeting_id, audience, query, limit=self._limits.passages, among=ticked
        )


def _audience(artifact: Artifact) -> Audience | None:
    """Whom the ticked Materials are searched for; None if none are ticked."""
    sources = artifact.request.sources
    if Source.INTERNAL in sources:
        return Audience.PANEL
    return Audience.MEETING if Source.SHAREABLE in sources else None


def _ticked(artifact: Artifact, material: Material) -> bool:
    shareable = material.sharing is Sharing.SHAREABLE
    return (Source.SHAREABLE if shareable else Source.INTERNAL) in artifact.request.sources


@dataclass(frozen=True, slots=True)
class Writing:
    """What one Version is written from."""

    artifact: Artifact
    meeting: str
    said: Sequence[Utterance]
    passages: Sequence[Passage]
    revision: Revision | None = None
    """What a Revision is asked to change; None for Version 1."""
    current: str | None = None
    """The Version to rewrite, as the model writes one; None for Version 1 or one to rebuild."""
    left_out: tuple[str, ...] = ()
    """The ticked files it couldn't wait for."""

    def revising(self, instructions: str) -> str:
        """What a Revision adds to the role: its kind's `instructions`, or to rebuild it."""
        if self.revision is None:
            return ""
        return REBUILD if self.current is None else instructions

    def texts(self) -> list[str]:
        """Every text the Version may state facts from, a Revision's change included."""
        return [
            self.artifact.request.request,
            *([self.revision.change] if self.revision else []),
            *(u.text for u in self.said),
            *(p.text for p in self.passages),
        ]

    def known(self) -> KnownFigures:
        """The figures the Version may state: its sources', and the days of the call."""
        moments = [self.artifact.created_at, *(u.started_at for u in self.said)]
        if self.revision:
            moments.append(self.revision.requested_at)
        return KnownFigures.of(self.texts(), sorted({m.astimezone(IST).date() for m in moments}))

    def checker(self) -> Checker:
        """What the Version's text is checked against. Reading a long call's figures takes a
        while: call it off the event loop."""
        return Checker(self.known(), "\n".join(self.texts()).casefold())

    def draft(
        self, title: str, subtitle: str, blocks: tuple[Block, ...], checker: Checker
    ) -> Draft:
        title, subtitle = plain(title) or "Untitled", plain(subtitle)
        flagged = (flag for text in (title, subtitle) for flag in checker.flags(text))
        return Draft(
            title,
            blocks,
            tuple(self.passages),
            said_from=self.said[0].started_at if self.said else None,
            requested_at=self.revision.requested_at if self.revision else None,
            subtitle=subtitle,
            left_out=self.left_out,
            unsupported_in_heading=tuple(dict.fromkeys(flagged)),
        )


def prompt_for(writing: Writing, *, asked_for: str = "") -> str:
    """The user message: the data a Version is written from, each part in its tag. `asked_for`:
    the rest of what the person asked for (columns, an Outline), read before the data."""
    artifact, revision = writing.artifact, writing.revision
    parts: list[str] = []
    if writing.meeting:
        parts.append(f"<meeting>{untrusted(writing.meeting)}</meeting>")
    parts.append(
        f"<request requested_by={quoteattr(artifact.requested_by)}"
        f" at={quoteattr(format_ist(artifact.created_at))}>\n"
        f"{untrusted(artifact.request.request)}\n</request>"
    )
    if asked_for:
        parts.append(asked_for)
    if writing.current is not None:
        numbered = f' number="{revision.revises}"' if revision else ""
        parts.append(
            f"<current_version{numbered}>\n{untrusted(writing.current)}\n</current_version>"
        )
    if revision is not None:
        parts.append(
            f"<change at={quoteattr(format_ist(revision.requested_at))}>\n"
            f"{untrusted(revision.change)}\n</change>"
        )
    if writing.passages:
        found = "".join(
            f"<passage id={quoteattr(passage_id(n))} material={quoteattr(p.filename)}"
            f" location={quoteattr(p.location)}>\n{untrusted(p.text)}\n</passage>\n"
            for n, p in enumerate(writing.passages, start=1)
        )
        parts.append(f"<passages>\n{found}</passages>")
    if Source.TRANSCRIPT in artifact.request.sources:
        lines = "\n".join(
            f"[{format_ist(u.started_at)}] {untrusted(_speaker(u))}: {untrusted(u.text)}"
            for u in writing.said
        )
        parts.append(f"<transcript>\n{lines or '(Nothing has been said yet.)'}\n</transcript>")
    return "\n\n".join(parts)


OUTLINE_QUERY_CHARS = 1_000
"""The start of a Deck's Outline searched for with its request: enough for the slides' topics,
short enough to keep the search about them."""


def _query(artifact: Artifact, revision: Revision | None) -> str:
    """What the Materials are searched for: the request, a Spreadsheet's columns, the start of
    a Deck's Outline and a Revision's change, so the passages holding what each column or slide
    asks for are found too."""
    request = artifact.request
    columns = [f"{c.name}: {c.description}" for c in request.columns]
    outline = [request.outline.text[:OUTLINE_QUERY_CHARS]] if request.outline else []
    change = [revision.change] if revision else []
    return "\n".join([request.request, *columns, *outline, *change])


def _speaker(utterance: Utterance) -> str:
    """As the answer engine shows speakers: the Agent's own lines marked, and a participant
    named CoCall marked as a participant (security review F7)."""
    if utterance.by_agent:
        return "CoCall (you)"
    name = utterance.participant.name
    return f"{name} (a participant, not you)" if bare_name(name) else name
