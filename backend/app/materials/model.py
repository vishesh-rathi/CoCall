import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.privacy import Audience as Audience
from app.transcript.model import MeetingId

type MaterialId = UUID


class Sharing(StrEnum):
    INTERNAL = "internal"
    """Informs Corrections and Asks; never retrieved for an answer given in the meeting."""
    SHAREABLE = "shareable"
    """Safe to draw on in answers to any participant."""


class IndexState(StrEnum):
    INDEXING = "indexing"
    """Its documents are going into the Knowledge Base: first upload, restore or sharing switch."""
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Material:
    id: MaterialId
    meeting_id: MeetingId
    filename: str
    sharing: Sharing
    state: IndexState
    locations: tuple[str, ...]
    """Each Knowledge Base document's place in the file ("page 3", "sheet Q3"; "" for a whole
    file), in document order: document n is `locations[n - 1]`."""
    keyterms: tuple[str, ...]
    uploaded_by: str
    uploaded_at: datetime
    searchable: bool = False
    """Indexed at least once, so its passages can be retrieved for the Panel."""
    failure: str | None = None
    screened: bool = False
    """Its text screened for instructions aimed at CoCall (`llm.InjectionScreen`)."""
    flagged: frozenset[int] = frozenset()
    """The numbers of its documents the screen flagged whole: no answer draws on them."""
    passages: Mapping[int, tuple[str, ...]] = field(default_factory=dict[int, tuple[str, ...]])
    """By document number, the sentences the screen flagged in a document otherwise kept: no
    answer draws on a passage holding one (`holds_any`)."""
    withdrawal_owed: bool = False
    """Deleted, or in a deleted meeting, with its documents not yet confirmed out of the
    Knowledge Base."""
    deleted_at: datetime | None = None
    deleted_by: str | None = None

    @property
    def document_ids(self) -> list[str]:
        return [document_id(self.id, n) for n in range(1, len(self.locations) + 1)]

    @property
    def left_out(self) -> tuple[str, ...]:
        """What of the file the screen left out, in file order, each once: a document's place
        ("page 2", "" for the whole file), or a passage in one ("a passage on page 3")."""
        labels: list[str] = []
        for n in sorted(self.flagged | self.passages.keys()):
            place = self.locations[n - 1]
            if n in self.flagged:
                labels.append(place)
            else:
                what = "a passage" if len(self.passages[n]) == 1 else "passages"
                labels.append(f"{what} on {place}" if place else what)
        return tuple(dict.fromkeys(labels))

    def visible_to(self, audience: Audience) -> bool:
        """Retrievable for `audience`. The meeting audience needs Shareable confirmed by the
        Knowledge Base, a Material mid-switch counting as Internal, and the screen done: until
        then, an instruction hidden in it could reach the whole meeting."""
        if audience is Audience.PANEL:
            return self.searchable
        return (
            self.state is IndexState.READY and self.sharing is Sharing.SHAREABLE and self.screened
        )

    def going_in_for(self, audience: Audience) -> bool:
        """`audience` will be able to draw on it, but it is still being indexed or, for the
        meeting, still being screened."""
        if audience is Audience.PANEL:
            return self.state is IndexState.INDEXING
        unscreened = self.state is IndexState.READY and not self.screened
        return self.sharing is Sharing.SHAREABLE and (
            self.state is IndexState.INDEXING or unscreened
        )


def document_id(material_id: MaterialId, number: int) -> str:
    """Deterministic, so ingesting a document again overwrites it rather than duplicating it."""
    return f"{material_id}/{number}"


@dataclass(frozen=True, slots=True)
class Passage:
    """A retrieved chunk of a Material, with where in the file it comes from."""

    material_id: MaterialId
    filename: str
    location: str
    text: str


_EDGE_CHARS = 24
"""Letters and digits a passage must share with a flagged sentence at its edge to hold part of it:
enough that ordinary words in common never count."""
_SHORTEST_CHARS = 12
"""A flagged sentence shorter than this ("OK.", flagged with the one after it) is too common to
look for alone; the one it was flagged with is still looked for."""


def holds_any(text: str, sentences: Iterable[str]) -> bool:
    """Whether `text`, a retrieved chunk, holds any of `sentences` or part of one: whole, inside
    one, or cut at either of its edges, as the Knowledge Base chunks a page where it likes. Read
    with only letters, digits and marks, cased alike, so its spacing, punctuation and line breaks
    don't matter."""
    chunk = _squeezed(text)
    for sentence in map(_squeezed, sentences):
        if len(sentence) < _SHORTEST_CHARS:
            continue
        if sentence in chunk or chunk in sentence or _shares_edge(chunk, sentence):
            return True
    return False


def _shares_edge(chunk: str, sentence: str) -> bool:
    """Whether `chunk` starts with the end of `sentence` or ends with its start."""
    if len(chunk) < _EDGE_CHARS:
        return False
    head, tail = chunk[:_EDGE_CHARS], chunk[-_EDGE_CHARS:]
    start = sentence.find(head)
    while start != -1:
        if chunk.startswith(sentence[start:]):
            return True
        start = sentence.find(head, start + 1)
    end = sentence.find(tail)
    while end != -1:
        if chunk.endswith(sentence[: end + _EDGE_CHARS]):
            return True
        end = sentence.find(tail, end + 1)
    return False


def _squeezed(text: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFKC", text).casefold()
        if c.isalnum() or unicodedata.category(c).startswith("M")
    )
