"""A model may finish after the Material it read has been purged."""

from app.answers import Answer, AskRepository
from app.core.db import SessionFactory
from app.materials import Audience
from app.verifier import Finding, MaterialCitation, Outcome, Source, Verdict, VerdictRepository
from tests.answers.sources import stored_meeting
from tests.fakes.accounts import signed_in


async def test_a_late_ask_never_puts_a_purged_passage_back(session_factory: SessionFactory) -> None:
    sources = await stored_meeting(session_factory)
    meeting_id = sources.meeting_id
    user = await signed_in(session_factory, email="asha@example.com", name="Asha")
    asks = AskRepository(session_factory)
    sources.materials.when_purged(asks.forget_material)
    [price] = await sources.materials.search(meeting_id, Audience.MEETING, "price")
    await sources.materials.delete(meeting_id, price.material_id, by="a@x", permanently=True)

    turn = await asks.add(
        meeting_id, user.id, "Price?", Answer("40 lakh", True, citations=(price,))
    )

    assert turn.drew_on_removed
    assert turn.citations == () and turn.materials == ()
    assert await asks.conversation(meeting_id, user.id) == [turn]


async def test_a_late_verdict_cannot_republish_purged_pricing(
    session_factory: SessionFactory,
) -> None:
    sources = await stored_meeting(session_factory, "Enterprise is 30 lakh")
    meeting_id = sources.meeting_id
    [line] = (await sources.transcripts.transcript(meeting_id)).utterances
    assert line.id is not None
    [price] = await sources.materials.search(meeting_id, Audience.MEETING, "price")
    citation = MaterialCitation(
        price.material_id, price.filename, price.location, price.text, price.text
    )
    finding = Finding(Source.MATERIALS, Outcome.CONTRADICTED, citation, "40 lakh")
    verdict = Verdict(meeting_id, line.id, line.text, Outcome.CONTRADICTED, (finding,))
    await sources.materials.delete(meeting_id, price.material_id, by="a@x", permanently=True)

    repository = VerdictRepository(session_factory)
    stored = await repository.store(verdict)

    assert stored.outcome is Outcome.UNVERIFIABLE
    assert stored.correction is None
    assert all(f.citation is None for f in stored.findings)
    assert await repository.of_meeting(meeting_id, Outcome.CONTRADICTED) == []
