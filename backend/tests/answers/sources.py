"""A stored meeting to answer from: what was said and two indexed Materials, one Shareable, one
Internal."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.answers import Answers, Moderation
from app.core.db import SessionFactory
from app.core.meeting_lookups import OwnerName, OwnersSide
from app.llm import Model, StreamingModel
from app.materials import MaterialRepository, MeetingMaterials, Sharing
from app.transcript.live import Change, Live
from app.transcript.model import MeetingId, Participant, Utterance
from app.transcript.repository import TranscriptRepository
from tests.conftest import create_meeting
from tests.llm.scripted_model import NO_KEYTERMS, Request, ScriptedModel
from tests.materials.fake_knowledge_base import FakeKnowledgeBase

START = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
PRIYA = Participant(key="1", name="Priya")
SHAREABLE_TEXT = "Enterprise: 40 lakh"
INTERNAL_TEXT = "Floor price: 30 lakh"


def _always(keys: frozenset[str]) -> OwnersSide:
    async def owners_side(_meeting_id: MeetingId) -> frozenset[str]:
        return keys

    return owners_side


def rewriting_to(query: str) -> ScriptedModel:
    """The fast model, rewriting every follow-up as `query`."""

    def script(_request: Request) -> dict[str, Any]:
        return {"query": query}

    return ScriptedModel(script)


@dataclass(frozen=True, slots=True)
class Sources:
    meeting_id: MeetingId
    transcripts: TranscriptRepository
    materials: MeetingMaterials
    knowledge_base: FakeKnowledgeBase

    def answers(
        self,
        model: Model,
        fast_model: Model | None = None,
        *,
        voice_model: StreamingModel | None = None,
        moderation: Moderation | None = None,
        owner_name: OwnerName | None = None,
        owners_side: frozenset[str] | None = None,
    ) -> Answers:
        return Answers(
            model,
            fast_model or rewriting_to("unused"),
            self.transcripts,
            self.materials,
            voice_model=voice_model,
            moderation=moderation,
            owner_name=owner_name,
            owners_side=None if owners_side is None else _always(owners_side),
        )

    async def add(self, name: str, text: str, *, by_agent: bool = False) -> None:
        """One more line in the Transcript, said a minute after the meeting's first."""
        at = START + timedelta(minutes=1, seconds=len(name) + len(text))
        participant = Participant(key=f"key-{name}-{by_agent}", name=name)
        await self.transcripts.store(
            Utterance(self.meeting_id, participant, at, at, text, "en-IN", by_agent=by_agent)
        )


async def stored_meeting(
    session_factory: SessionFactory, *said: str, with_materials: bool = True
) -> Sources:
    meeting = await create_meeting(session_factory)
    transcripts = TranscriptRepository(session_factory)
    for second, text in enumerate(said):
        at = START + timedelta(seconds=second)
        await transcripts.store(Utterance(meeting.id, PRIYA, at, at, text, "en-IN"))
    knowledge_base = FakeKnowledgeBase()
    materials = MeetingMaterials(
        MaterialRepository(session_factory), knowledge_base, NO_KEYTERMS, feed=Live[Change]()
    )
    if with_materials:
        shared = await materials.upload(
            meeting.id, filename="pricing.txt", content=SHAREABLE_TEXT.encode(), uploaded_by="a@x"
        )
        await materials.set_sharing(meeting.id, shared.id, Sharing.SHAREABLE)
        await materials.upload(
            meeting.id, filename="margins.txt", content=INTERNAL_TEXT.encode(), uploaded_by="a@x"
        )
        await materials.poll_indexing()
    return Sources(meeting.id, transcripts, materials, knowledge_base)
