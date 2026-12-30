import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import pytest

from app.core.db import SessionFactory
from app.core.meeting_lookups import PrivateNames, WebShare
from app.core.web import Page, SearchResult
from app.llm import ModelError
from app.materials import (
    DocumentState,
    Material,
    MaterialId,
    MaterialRepository,
    MeetingMaterials,
)
from app.meetings import MeetingPhase, MeetingRepository
from app.transcript.live import Change, Live
from app.transcript.model import MeetingId, Participant, Utterance
from app.transcript.repository import TranscriptRepository
from app.verifier import (
    Gates,
    Outcome,
    Source,
    Verdict,
    VerdictRepository,
    Verifier,
    VerifierLimits,
)
from tests.conftest import create_meeting
from tests.fakes.web import FakeWeb
from tests.llm.scripted_model import NO_KEYTERMS, Request, Script, ScriptedModel
from tests.materials.fake_knowledge_base import FakeKnowledgeBase
from tests.verifier.fakes import PUBLIC, RBI, RBI_PAGE, FixedDecisions

RAVI = Participant(key="2", name="Ravi Kumar")
COCALL = Participant(key="cocall-agent", name="CoCall")
START = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
PRICING = b"Enterprise: 40 lakh"


def fast(*claims: tuple[str, bool], query: str = "RBI policy repo rate") -> ScriptedModel:
    """The fast model: spots `claims` (text, specific) and writes `query` for the web."""

    def script(request: Request) -> dict[str, Any]:
        if request.schema.__name__ == "_Query":
            return {"query": query}
        return {"claims": [{"text": text, "specific": specific} for text, specific in claims]}

    return ScriptedModel(script)


def frontier(request: Request) -> dict[str, Any]:
    """The judge: Materials contradict 30 lakh; the web says 6.25%."""
    if request.schema.__name__ == "_WebJudgement":
        return {
            "outcome": "contradicted",
            "source": 1,
            "trusted": True,
            "trust_reason": "The regulator itself",
            "same_entity_measure_period": True,
            "quote": "kept the policy repo rate at 6.25 per cent",
            "figure_date": "5 Dec 2026",
            "confidence": "high",
            "correction": "The repo rate is 6.25%.",
        }
    if "Enterprise" not in request.prompt:
        return {"outcome": "unverifiable", "confidence": "low", "passage": None, "correction": None}
    return {
        "outcome": "contradicted",
        "confidence": "high",
        "passage": "P1",
        "quote": "Enterprise: 40 lakh",
        "correction": "pricing.txt says Enterprise is 40 lakh.",
    }


class Setup:
    def __init__(
        self,
        session_factory: SessionFactory,
        spotter: ScriptedModel,
        *,
        claim_gate: FixedDecisions | None = None,
        web_gate: FixedDecisions | None = None,
        subject_gate: FixedDecisions | None = None,
        judge: Script = frontier,
        phase: MeetingPhase = MeetingPhase.ACTIVE,
        private_names: PrivateNames | None = None,
        web_share: WebShare | None = None,
        web: FakeWeb | None = None,
        limits: VerifierLimits | None = None,
    ) -> None:
        self.phase = phase
        self.meetings = MeetingRepository(session_factory)
        self.transcripts = TranscriptRepository(session_factory)
        self.knowledge_base = FakeKnowledgeBase()
        self.materials = MeetingMaterials(
            MaterialRepository(session_factory),
            self.knowledge_base,
            NO_KEYTERMS,
            feed=Live[Change](),
        )
        self.materials.when_purged(self._forget)
        self.verdicts = VerdictRepository(session_factory)
        self.live = Live[Verdict]()
        self.spotter = spotter
        self.judge = ScriptedModel(judge)
        self.claim_gate = claim_gate or FixedDecisions(p=0.9)
        self.web = web or FakeWeb([RBI], [RBI_PAGE])
        self.verifier = Verifier(
            fast_model=spotter,
            model=self.judge,
            gates=Gates(
                self.claim_gate,
                0.2,
                web_gate or FixedDecisions(),
                0.9,
                subject_gate or FixedDecisions(),
                0.6,
            ),
            transcripts=self.transcripts,
            materials=self.materials,
            verdicts=self.verdicts,
            feed=self.live,
            web=self.web,
            web_checks_on=self.meetings.web_checks_on,
            phase_of=self._phase_of,
            private_names=private_names or self.meetings.private_names,
            web_share=web_share,
            limits=limits or VerifierLimits(),
        )

    async def _phase_of(self, _meeting_id: MeetingId) -> MeetingPhase:
        return self.phase

    async def _forget(self, material_id: MaterialId) -> None:
        await self.verifier.forget_material(material_id)

    async def said(self, meeting_id: MeetingId, text: str, seconds: int = 0) -> Utterance:
        at = START + timedelta(seconds=seconds)
        return await self.transcripts.store(Utterance(meeting_id, RAVI, at, at, text, "en-IN"))

    async def pricing(self, meeting_id: MeetingId) -> Material:
        material = await self.materials.upload(
            meeting_id, filename="pricing.txt", content=PRICING, uploaded_by="a@x"
        )
        await self.materials.poll_indexing()
        return material


async def test_a_claim_contradicted_by_a_retrieved_passage_is_stored_and_pushed_live(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    await setup.said(meeting.id, "Let's talk money.")
    utterance = await setup.said(meeting.id, "Enterprise is 30 lakh only.", seconds=5)

    async with setup.live.subscribe(meeting.id) as pushed:
        [verdict] = await setup.verifier.check(utterance)
        assert await anext(pushed) == verdict

    assert verdict.outcome is Outcome.CONTRADICTED
    assert verdict.correction == "pricing.txt says Enterprise is 40 lakh."
    finding = verdict.finding(Source.MATERIALS)
    assert finding is not None and finding.citation is not None
    assert finding.citation.quote == "Enterprise: 40 lakh"
    assert await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED) == [verdict]
    assert setup.knowledge_base.queries == ["Enterprise costs 30 lakh."]
    [spot] = setup.spotter.requests
    assert "Ravi Kumar: Let's talk money." in spot.prompt


async def test_a_contradiction_about_something_other_than_the_claim_is_no_correction(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        subject_gate=FixedDecisions(p=0.1),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))

    assert verdict.outcome is Outcome.UNVERIFIABLE
    assert verdict.correction is None


async def test_chit_chat_below_the_claim_threshold_makes_no_spotter_call(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("unused", True)), claim_gate=FixedDecisions(p=0.1))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    assert await setup.verifier.check(await setup.said(meeting.id, "Hi everyone!")) == []
    assert setup.spotter.requests == []


async def test_a_failed_claim_gate_still_spots(session_factory: SessionFactory) -> None:
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        claim_gate=FixedDecisions(failing=True),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    assert len(await setup.verifier.check(await setup.said(meeting.id, "30 lakh."))) == 1


async def test_a_meeting_without_materials_or_web_checks_makes_no_model_calls(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    await setup.meetings.set_web_checks(meeting.id, False)

    assert await setup.verifier.check(await setup.said(meeting.id, "30 lakh only.")) == []
    assert setup.claim_gate.states == [] and setup.spotter.requests == []


async def test_the_agents_own_answer_is_never_checked_for_claims(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    answer = await setup.transcripts.store(
        Utterance(
            meeting.id, COCALL, START, START, "Enterprise is 30 lakh.", "en-IN", by_agent=True
        )
    )

    assert await setup.verifier.check(answer) == []
    assert setup.claim_gate.states == [] and setup.spotter.requests == []
    assert setup.judge.requests == []


async def test_a_claim_without_specifics_waits_for_the_post_call_pass(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise is cheaper than before.", False)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [waiting] = await setup.verifier.check(await setup.said(meeting.id, "It's cheaper now."))
    assert waiting.outcome is None and setup.judge.requests == []

    await setup.verifier.judge_remaining(meeting.id)

    assert await setup.verdicts.awaiting_judgement(meeting.id) == []
    assert len(setup.judge.requests) == 1


async def test_a_web_eligible_claim_gets_both_findings_and_conflicting_sources_when_they_disagree(
    session_factory: SessionFactory,
) -> None:
    def materials_agree(request: Request) -> dict[str, Any]:
        agreed = {"outcome": "supported"} if request.schema.__name__ == "_Judgement" else {}
        return frontier(request) | agreed

    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh and the repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        judge=materials_agree,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "30 lakh, repo at 6.5."))

    assert verdict.outcome is Outcome.CONFLICTING
    assert {f.source: f.outcome for f in verdict.findings} == {
        Source.MATERIALS: Outcome.SUPPORTED,
        Source.WEB: Outcome.CONTRADICTED,
    }
    assert verdict.correction is None
    assert setup.web.queries == ["RBI policy repo rate"]


async def test_a_meeting_past_its_share_of_web_lookups_checks_no_more_claims_online(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("The repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        web_share=lambda _meeting_id: False,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Repo at 6.5."))

    web = verdict.finding(Source.WEB)
    assert web is not None and web.outcome is Outcome.UNVERIFIABLE
    await setup.verifier.sweep_once()
    assert setup.web.queries == []


async def test_a_web_check_tried_again_takes_no_more_of_the_meetings_share(
    session_factory: SessionFactory,
) -> None:
    taken: list[MeetingId] = []

    def share(meeting_id: MeetingId) -> bool:
        taken.append(meeting_id)
        return True

    async def unreachable(_meeting_id: MeetingId) -> list[str]:
        raise ConnectionError("database went away")

    setup = Setup(
        session_factory,
        fast(("The repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        private_names=unreachable,
        web_share=share,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Repo at 6.5."))
    await setup.verifier.sweep_once()
    await setup.verifier.sweep_once()

    assert verdict.finding(Source.WEB) is None
    assert taken == [meeting.id]


async def test_a_web_query_naming_the_meetings_client_is_never_sent(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Their revenue grew 40% last year.", True), query="bharat steel revenue FY25"),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    await setup.meetings.set_client_name(meeting.id, "Bharat Steel Ltd")

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Revenue grew 40%."))

    assert verdict.web_eligible
    assert setup.web.queries == []


async def test_a_web_query_naming_a_codename_from_the_materials_is_never_sent(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Zephyr cut freight costs 40%.", True), query="Zephyr freight cost savings"),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    await setup.materials.upload(
        meeting.id,
        filename="plan.txt",
        content=b"Costs fall once the Zephyr rollout is done.",
        uploaded_by="a@x",
    )
    await setup.materials.poll_indexing()

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Zephyr cut 40%."))

    assert verdict.web_eligible
    assert setup.web.queries == []


async def test_a_failing_web_check_still_keeps_the_materials_finding_for_a_retry(
    session_factory: SessionFactory,
) -> None:
    async def unreachable(_meeting_id: MeetingId) -> list[str]:
        raise ConnectionError("database went away")

    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        private_names=unreachable,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))

    assert verdict.outcome is Outcome.CONTRADICTED
    assert verdict.web_eligible
    assert verdict.finding(Source.WEB) is None
    assert await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED)


async def test_with_web_checks_off_nothing_is_sent_to_the_web(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("The repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    await setup.meetings.set_web_checks(meeting.id, False)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Repo is 6.5."))

    assert verdict.web_eligible
    assert setup.web.queries == []
    assert verdict.finding(Source.WEB) is None


async def test_a_claim_judged_while_a_material_is_indexing_is_judged_again_once_ready(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    setup.knowledge_base.state = DocumentState.INDEXING
    await setup.pricing(meeting.id)

    [first] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    assert (first.outcome, first.awaiting_indexing) == (Outcome.UNVERIFIABLE, True)

    setup.knowledge_base.state = DocumentState.INDEXED
    assert await setup.materials.poll_indexing() == {meeting.id}
    await setup.verifier.recheck_after_indexing(meeting.id)

    [again] = await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED)
    assert (again.id, again.awaiting_indexing) == (first.id, False)


async def test_the_sweep_judges_again_a_claim_whose_material_became_ready_unannounced(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    setup.knowledge_base.state = DocumentState.INDEXING
    await setup.pricing(meeting.id)
    [first] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    setup.knowledge_base.state = DocumentState.INDEXED
    await setup.materials.poll_indexing()  # Ready, but nobody told the Verifier.

    await setup.verifier.sweep_once()

    [again] = await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED)
    assert (again.id, again.awaiting_indexing) == (first.id, False)


async def test_a_meeting_deleted_mid_check_is_no_error(session_factory: SessionFactory) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    utterance = await setup.said(meeting.id, "Enterprise is 30 lakh only.")
    await setup.meetings.delete(meeting.id)

    assert await setup.verifier.check(utterance) == []


NOT_CHECKABLE = {"confidential": 0.05, "public_checkable": 0.05, "not_checkable": 0.9}


async def test_a_claim_the_web_cannot_check_is_still_judged_against_the_materials(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=NOT_CHECKABLE),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))

    assert verdict.outcome is Outcome.CONTRADICTED
    assert not verdict.web_eligible
    assert setup.web.queries == []


async def test_a_claim_spotted_after_the_call_ended_is_judged_at_once(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Enterprise is cheaper than before.", False)),
        phase=MeetingPhase.OVER,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is cheaper."))

    assert verdict.outcome is not None
    assert await setup.verdicts.awaiting_judgement(meeting.id) == []


async def test_the_sweep_judges_claims_left_waiting_in_a_meeting_that_is_over(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise is cheaper than before.", False)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    [waiting] = await setup.verifier.check(await setup.said(meeting.id, "It's cheaper now."))

    await setup.verifier.sweep_once()
    assert await setup.verdicts.awaiting_judgement(meeting.id) == [waiting]

    setup.phase = MeetingPhase.OVER
    await setup.verifier.sweep_once()
    assert await setup.verdicts.awaiting_judgement(meeting.id) == []


async def test_the_sweep_makes_a_web_check_that_could_not_be_made_before(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("The repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    setup.web.down = True

    [first] = await setup.verifier.check(await setup.said(meeting.id, "Repo is 6.5."))
    assert first.finding(Source.WEB) is None

    setup.web.down = False
    async with setup.live.subscribe(meeting.id) as pushed:
        await setup.verifier.sweep_once()
        again = await anext(pushed)

    assert again.id == first.id
    assert again.outcome is Outcome.CONTRADICTED
    web = again.finding(Source.WEB)
    assert web is not None and web.outcome is Outcome.CONTRADICTED


async def test_a_material_purged_for_good_leaves_nothing_in_the_verdicts(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    assert verdict.outcome is Outcome.CONTRADICTED

    await setup.materials.delete(meeting.id, material.id, by="a@x", permanently=True)

    [after] = await setup.verdicts.of_meeting(meeting.id, *Outcome)
    assert after.id == verdict.id
    assert after.outcome is Outcome.UNVERIFIABLE
    assert after.correction is None
    assert "40 lakh" not in repr(after.findings)


async def test_a_rejudgement_read_before_a_purge_never_writes_the_purged_material_back(
    session_factory: SessionFactory,
) -> None:
    """A sweep reads a Verdict, judges it at length, then writes: a purge in between must win,
    or the quote and correction it removed come back (ADR 0014)."""
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    [read] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    judged_meanwhile = replace(read, specific=not read.specific)  # still citing the Material

    await setup.materials.delete(meeting.id, material.id, by="a@x", permanently=True)
    written = await setup.verdicts.replace(judged_meanwhile, was=read)

    assert written is None
    [after] = await setup.verdicts.of_meeting(meeting.id, *Outcome)
    assert after.correction is None
    assert "40 lakh" not in repr(after.findings)


async def test_a_material_in_the_trash_leaves_the_verdicts_at_once(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    assert verdict.outcome is Outcome.CONTRADICTED

    await setup.materials.delete(meeting.id, material.id, by="a@x")
    trashed = {m.id for m in await setup.materials.trashed(meeting.id)}

    assert await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED, trashed=trashed) == []
    [kept] = await setup.verdicts.of_meeting(meeting.id, *Outcome, trashed=trashed)
    assert kept.outcome is Outcome.UNVERIFIABLE
    assert "40 lakh" not in repr(kept.findings)


async def test_indexing_finishing_between_retrieval_and_verdict_is_not_missed(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)))
    meeting = await create_meeting(session_factory)
    setup.knowledge_base.state = DocumentState.INDEXING
    await setup.pricing(meeting.id)
    search = setup.materials.search

    async def finish_after_search(*args: Any, **kwargs: Any) -> Any:
        passages = await search(*args, **kwargs)
        setup.knowledge_base.state = DocumentState.INDEXED
        for ready in await setup.materials.poll_indexing():
            await setup.verifier.recheck_after_indexing(ready)
        return passages

    monkeypatch.setattr(setup.materials, "search", finish_after_search)
    [first] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    assert first.outcome is Outcome.UNVERIFIABLE
    await setup.verifier.sweep_once()
    [again] = await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED)
    assert again.id == first.id


class SlowWeb(FakeWeb):
    """A web that answers only once `released`."""

    def __init__(self) -> None:
        super().__init__([RBI], [RBI_PAGE])
        self.asked = anyio.Event()
        self.released = anyio.Event()

    async def search(self, query: str, *, exclude_domains: Sequence[str]) -> list[SearchResult]:
        self.asked.set()
        await self.released.wait()
        return await super().search(query, exclude_domains=exclude_domains)


NO_GRACE = VerifierLimits(web_grace_s=0.0)


def web_supports(request: Request) -> dict[str, Any]:
    supported = {"outcome": "supported"} if request.schema.__name__ == "_WebJudgement" else {}
    return frontier(request) | supported


async def test_a_correction_doesnt_wait_for_a_slow_web_which_updates_it(
    session_factory: SessionFactory,
) -> None:
    web = SlowWeb()
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        judge=web_supports,
        web=web,
        limits=NO_GRACE,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    utterance = await setup.said(meeting.id, "Enterprise is 30 lakh.")

    async with setup.live.subscribe(meeting.id) as pushed, anyio.create_task_group() as tasks:
        tasks.start_soon(setup.verifier.check, utterance)
        first = await asyncio.wait_for(anext(pushed), 5)
        await setup.verifier.sweep_once()  # The first web check is under way: not made twice.
        web.released.set()
        updated = await asyncio.wait_for(anext(pushed), 5)

        assert first.outcome is Outcome.CONTRADICTED
        assert first.finding(Source.WEB) is None
        assert (updated.id, updated.outcome) == (first.id, Outcome.CONFLICTING)
        assert updated.correction is None
        assert len(web.queries) == 1
        assert await setup.verdicts.of_meeting(meeting.id, *Outcome) == [updated]


async def test_a_web_finding_that_comes_soon_is_shown_with_the_materials_one(
    session_factory: SessionFactory,
) -> None:
    """Conflicting Sources known within the grace never show as a Correction first."""
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        judge=web_supports,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    async with setup.live.subscribe(meeting.id) as pushed:
        [verdict] = await setup.verifier.check(await setup.said(meeting.id, "30 lakh."))
        assert await anext(pushed) == verdict

    assert verdict.outcome is Outcome.CONFLICTING


async def test_a_slow_web_holds_up_no_other_utterance(session_factory: SessionFactory) -> None:
    web = SlowWeb()
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        web=web,
        limits=VerifierLimits(max_concurrent_checks=1, web_grace_s=0.0),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    first = await setup.said(meeting.id, "Enterprise is 30 lakh.")
    second = await setup.said(meeting.id, "Yes, 30 lakh.", seconds=5)

    async with setup.live.subscribe(meeting.id) as pushed, anyio.create_task_group() as tasks:
        tasks.start_soon(setup.verifier.check, first)
        tasks.start_soon(setup.verifier.check, second)
        shown = {(await asyncio.wait_for(anext(pushed), 5)).utterance_id for _ in range(2)}
        web.released.set()

        assert shown == {first.id, second.id}


async def test_a_material_purged_while_the_web_is_checked_stays_gone_from_the_verdict(
    session_factory: SessionFactory,
) -> None:
    web = SlowWeb()
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        web=web,
        limits=NO_GRACE,
    )
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    utterance = await setup.said(meeting.id, "Enterprise is 30 lakh.")

    async with setup.live.subscribe(meeting.id) as pushed, anyio.create_task_group() as tasks:
        tasks.start_soon(setup.verifier.check, utterance)
        await asyncio.wait_for(anext(pushed), 5)
        await setup.materials.delete(meeting.id, material.id, by="a@x", permanently=True)
        web.released.set()

    [after] = await setup.verdicts.of_meeting(meeting.id, *Outcome)
    assert after.correction == "The repo rate is 6.25%."  # the web's, not the purged Material's
    assert "40 lakh" not in repr(after.findings)


async def test_a_claim_that_couldnt_be_judged_is_told_from_unverifiable_and_tried_again(
    session_factory: SessionFactory,
) -> None:
    down = True

    def judge(request: Request) -> dict[str, Any]:
        if down:
            raise ModelError("overloaded")
        return frontier(request)

    setup = Setup(session_factory, fast(("Enterprise costs 30 lakh.", True)), judge=judge)
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [first] = await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    assert (first.outcome, first.finding(Source.MATERIALS)) == (Outcome.UNVERIFIABLE, None)

    down = False
    await setup.verifier.sweep_once()

    [again] = await setup.verdicts.of_meeting(meeting.id, Outcome.CONTRADICTED)
    assert again.id == first.id


async def test_a_claim_judged_unverifiable_is_not_judged_again(
    session_factory: SessionFactory,
) -> None:
    unsure = {"outcome": "unverifiable", "confidence": "low"}
    nothing = {"passage": None, "quote": None, "correction": None}
    setup = Setup(
        session_factory,
        fast(("The office is in Pune.", True)),
        judge=lambda _request: unsure | nothing,
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)

    [verdict] = await setup.verifier.check(await setup.said(meeting.id, "We're in Pune."))
    asked = len(setup.knowledge_base.queries)
    await setup.verifier.sweep_once()

    assert verdict.finding(Source.MATERIALS) is not None
    assert len(setup.knowledge_base.queries) == asked


async def test_a_web_check_that_keeps_failing_is_tried_ever_less_often(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("The repo rate is 6.5%.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    setup.web.down = True

    await setup.verifier.check(await setup.said(meeting.id, "Repo is 6.5."))
    for _ in range(5):
        await setup.verifier.sweep_once()

    assert len(setup.web.queries) == 2  # the check, and one retry until its wait is over


async def test_a_web_finding_is_still_kept_once_the_cited_material_is_in_the_trash(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
    )
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    setup.web.down = True
    await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    await setup.materials.delete(meeting.id, material.id, by="a@x")
    setup.web.down = False

    await setup.verifier.sweep_once()
    asked = len(setup.web.queries)
    await setup.verifier.sweep_once()

    [stored] = await setup.verdicts.of_meeting(meeting.id, *Outcome)
    assert stored.finding(Source.WEB) is not None
    assert len(setup.web.queries) == asked


async def test_a_retry_whose_write_is_refused_waits_before_the_next_one(
    session_factory: SessionFactory,
) -> None:
    down = True

    def judge(request: Request) -> dict[str, Any]:
        if down and request.schema.__name__ == "_Judgement":
            raise ModelError("overloaded")
        return frontier(request)

    class TrashingWeb(FakeWeb):
        """The cited Material goes to the Trash while its Claim is judged again."""

        async def fetch(self, urls: Sequence[str]) -> list[Page]:
            if not down and not await setup.materials.trashed(meeting.id):
                await setup.materials.delete(meeting.id, material.id, by="a@x")
            return await super().fetch(urls)

    setup = Setup(
        session_factory,
        fast(("Enterprise costs 30 lakh.", True)),
        web_gate=FixedDecisions(choices=PUBLIC),
        judge=judge,
        web=TrashingWeb([RBI], [RBI_PAGE]),
    )
    meeting = await create_meeting(session_factory)
    material = await setup.pricing(meeting.id)
    await setup.verifier.check(await setup.said(meeting.id, "Enterprise is 30 lakh."))
    down = False

    await setup.verifier.sweep_once()
    asked = len(setup.web.queries)
    await setup.verifier.sweep_once()

    assert len(setup.web.queries) == asked


async def test_the_post_call_pass_judges_nothing_of_a_deleted_meeting(
    session_factory: SessionFactory,
) -> None:
    setup = Setup(session_factory, fast(("They're a great team.", False)))
    meeting = await create_meeting(session_factory)
    await setup.pricing(meeting.id)
    await setup.verifier.check(await setup.said(meeting.id, "They're a great team."))
    await setup.meetings.mark_deleted(meeting.id, by="a@x")
    setup.phase = MeetingPhase.GONE

    await setup.verifier.judge_remaining(meeting.id)

    assert setup.judge.requests == []


async def test_the_post_call_pass_judges_several_claims_at_once_each_taking_one_web_share(
    session_factory: SessionFactory,
) -> None:
    class BothAtOnce(FakeWeb):
        """Answers no search until two are under way."""

        def __init__(self) -> None:
            super().__init__([RBI], [RBI_PAGE])
            self.both = asyncio.Barrier(2)

        async def search(self, query: str, *, exclude_domains: Sequence[str]) -> list[SearchResult]:
            await self.both.wait()
            return await super().search(query, exclude_domains=exclude_domains)

    taken: list[MeetingId] = []

    def share(meeting_id: MeetingId) -> bool:
        taken.append(meeting_id)
        return True

    setup = Setup(
        session_factory,
        fast(("The repo rate is high.", False), ("The repo rate is falling.", False)),
        web_gate=FixedDecisions(choices=PUBLIC),
        web=BothAtOnce(),
        web_share=share,
    )
    meeting = await create_meeting(session_factory)
    await setup.verifier.check(await setup.said(meeting.id, "Repo is high and falling."))

    with anyio.fail_after(10):
        await setup.verifier.judge_remaining(meeting.id)

    assert len(setup.web.queries) == 2
    assert taken == [meeting.id, meeting.id]
