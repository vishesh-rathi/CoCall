"""One question and everything its answer may rest on, gathered before the model is asked."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.answers.guardrails import SourceFigures, naming_figures, source_figures
from app.answers.web import WebSource
from app.core.ist import IST
from app.materials import Passage
from app.privacy import private_safe_query
from app.transcript.model import MeetingId, Transcript, Utterance


@dataclass(frozen=True, slots=True, kw_only=True)
class Gathered:
    meeting_id: MeetingId
    question: str
    asked_by: str
    asker: str | None
    """The asker's participant key, when they are in the call."""
    transcript: Transcript
    passages: Sequence[Passage]
    searched: bool
    """Whether the Materials could be searched."""
    indexing: bool
    """Whether a Material the audience may see was still Indexing when they were."""
    web: bool
    """Whether the answer may look something up on the web."""
    withheld_names: Sequence[str]
    """Names beyond the participants' no web query may carry."""
    owners_side: frozenset[str]
    """The participant keys marked as the Owner's Side; empty when nobody is marked."""

    def safe_query(self, query: str) -> str | None:
        """`query` if it may go to a search engine, else None (`private_safe_query`): the one
        rule for every web lookup an answer makes (ADR 0016)."""
        said = self.transcript.utterances
        passages = [p.text for p in self.passages]
        return private_safe_query(
            query,
            question=self.question,
            names=[self.asked_by, *{u.participant.name for u in said}, *self.withheld_names],
            private=[*(u.text for u in said), *passages],
            materials=passages,
        )

    def meeting_figures(self, found_online: Iterable[WebSource] = ()) -> SourceFigures:
        """The figures an answer for the meeting may state (`guardrails.source_figures`): what the
        Owner's Side said, what was shared and what was found online. Never the question, nor the
        asker's own lines, nor CoCall's: whoever asks CoCall to confirm a figure can't be its
        source (security review F4); nor, once anyone is marked as the Owner's Side, what the
        other side said, so a client's "40%" doesn't let CoCall commit the host to 40%."""
        said = [u.text for u in self.transcript.utterances if self._may_back(u)]
        started = [u.started_at for u in self.transcript.utterances]
        on = max(started).astimezone(IST).date() if started else None
        return (
            source_figures([*said, *(s.text for s in found_online)], on=on)
            | source_figures([p.text for p in self.passages], on=on, headed=True)
            | naming_figures([f"{p.filename} {p.location}" for p in self.passages], started)
        )

    def _may_back(self, utterance: Utterance) -> bool:
        """The asker's lines are known by their participant key, so a new display name doesn't
        make them a source; without one, by their name."""
        speaker = utterance.participant
        if utterance.by_agent or (self.owners_side and speaker.key not in self.owners_side):
            return False
        if self.asker is not None:
            return speaker.key != self.asker
        return speaker.name.strip().casefold() != self.asked_by.strip().casefold()
