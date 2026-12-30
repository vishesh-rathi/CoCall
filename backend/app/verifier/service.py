"""The Verifier: each stored Utterance is checked in the background (ADR 0011, ADR 0012).

Call 1 drops chit-chat before the spotter; call 2 routes each Claim. Claims with a number, date
or named thing are judged live, the rest once the meeting is over. Each Claim gets a Materials
Finding from passages retrieved for it (Internal ones included: Corrections are private, ADR 0003)
and, when Web-eligible and the meeting's web checks are on, a web Finding in parallel. Verdicts are
stored and pushed live to the Panel: a Materials Finding doesn't wait long for a slow web one,
which updates the Verdict when it comes.

Nothing is left behind: `sweep` runs for as long as the app does and judges every Claim still
waiting in a meeting that is over (checks that finished after the post-call pass, a restart
mid-pass) and tries again each Finding that couldn't be made (TinyFish, the Knowledge Base or
the model down), ever less often. A Verdict without a Source's Finding is one still to be made;
Unverifiable is a Finding. One meeting is judged by one pass at a time.
"""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import anyio
from anyio.abc import TaskGroup

from app.core import tracing
from app.core.db import MeetingGoneError
from app.core.locks import KeyedLocks
from app.core.meeting_lookups import MeetingFlag, PrivateNames, WebShare
from app.llm import Model
from app.materials import Audience, MaterialId, MeetingMaterials, Passage
from app.meetings.model import MeetingPhase
from app.transcript.live import Publisher
from app.transcript.model import MeetingId, Utterance
from app.transcript.repository import TranscriptRepository
from app.verifier.evidence import MIN_QUOTE_CHARS
from app.verifier.gates import ClaimKind, Gates
from app.verifier.judging import judge
from app.verifier.model import Finding, Outcome, Source, Verdict, VerdictId, combined
from app.verifier.repository import VerdictRepository
from app.verifier.spotting import MAX_CLAIMS, SpottedClaim, spot_claims
from app.verifier.web import DEFAULT_WEB_LIMITS, WebLimits, WebSearch, web_finding
from app.verifier.web import UNVERIFIABLE as WEB_UNVERIFIABLE

log = logging.getLogger(__name__)


type PhaseOf = Callable[[MeetingId], Awaitable[MeetingPhase]]


@dataclass(frozen=True, slots=True)
class VerifierLimits:
    max_concurrent_checks: int = 8
    """Utterances checked at once across the process; a burst can't flood the model."""
    max_concurrent_web_checks: int = 8
    """Claims looked up at once, apart from `max_concurrent_checks`: a slow web must not hold up
    the next Utterances' Corrections."""
    web_grace_s: float = 4.0
    """How long a Materials Finding waits for the web one before it is shown alone. Long enough
    that a quick web Finding which disagrees shows as Conflicting Sources from the start."""
    context_utterances: int = 4
    """Earlier Utterances the gate and spotter see, to resolve "it" and "that plan"."""
    max_claims: int = MAX_CLAIMS
    passages_judged: int = 8
    """Retrieved passages the judge reads: a short input guards against false Corrections."""
    min_quote_chars: int = MIN_QUOTE_CHARS
    sweep_interval_s: float = 60.0
    """How often Claims left without an outcome, or without a Finding, are judged."""
    retry_window: timedelta = timedelta(hours=6)
    """How long after a Claim its missing Finding is retried."""
    retry_backoff_s: float = 120.0
    """The wait after a retry that failed, doubled after each one."""
    max_retry_backoff_s: float = 3600.0
    web: WebLimits = DEFAULT_WEB_LIMITS
    max_concurrent_rejudgements: int = 4
    """Claims judged again at once across the process, by post-call passes and the sweep."""


DEFAULT_VERIFIER_LIMITS = VerifierLimits()


async def _always_active(_meeting_id: MeetingId) -> MeetingPhase:
    return MeetingPhase.ACTIVE


class _WebCheck:
    """A web Finding being made while its Verdict goes ahead."""

    def __init__(self) -> None:
        self._made = anyio.Event()
        self._finding: Finding | None = None

    def made(self, finding: Finding | None) -> None:
        self._finding = finding
        self._made.set()

    @property
    def done(self) -> bool:
        return self._made.is_set()

    async def finding(self) -> Finding | None:
        """None if it couldn't be made now."""
        await self._made.wait()
        return self._finding


@dataclass(frozen=True, slots=True)
class _Begun:
    """A Verdict on what is known so far, and the web check still under way."""

    verdict: Verdict
    web: _WebCheck | None = None


@dataclass(slots=True)
class _Retries:
    """When each Verdict's missing Finding may be tried again. In memory: a restart only means
    one early try."""

    first_wait_s: float
    longest_wait_s: float
    _failed: dict[VerdictId, tuple[int, float]] = field(
        default_factory=dict[VerdictId, tuple[int, float]]
    )

    def due(self, verdict_id: VerdictId) -> bool:
        _, at = self._failed.get(verdict_id, (0, 0.0))
        return anyio.current_time() >= at

    def failed(self, verdict_id: VerdictId) -> None:
        times, _ = self._failed.get(verdict_id, (0, 0.0))
        wait = min(self.first_wait_s * 2.0**times, self.longest_wait_s)
        self._failed[verdict_id] = (times + 1, anyio.current_time() + wait)

    def keep_only(self, missing: set[VerdictId]) -> None:
        self._failed = {key: value for key, value in self._failed.items() if key in missing}


class Verifier:
    def __init__(
        self,
        *,
        fast_model: Model,
        model: Model,
        gates: Gates,
        transcripts: TranscriptRepository,
        materials: MeetingMaterials,
        verdicts: VerdictRepository,
        feed: Publisher[Verdict],
        web: WebSearch,
        web_checks_on: MeetingFlag,
        phase_of: PhaseOf = _always_active,
        private_names: PrivateNames | None = None,
        limits: VerifierLimits = DEFAULT_VERIFIER_LIMITS,
        web_share: WebShare | None = None,
    ) -> None:
        """`phase_of` says whether a meeting is still on, over or deleted. A web query naming a
        participant, or anyone in `private_names`, is never sent. `web_share` takes each Claim's
        web check, retries included, from the meeting's share of the day's web allowance; past
        it, the web Finding is Unverifiable for good (ticket 28)."""
        self._fast_model = fast_model
        self._model = model
        self._gates = gates
        self._transcripts = transcripts
        self._materials = materials
        self._verdicts = verdicts
        self._feed = feed
        self._web = web
        self._web_checks_on = web_checks_on
        self._phase_of = phase_of
        self._private_names = private_names
        self._web_share = web_share
        self._limits = limits
        self._capacity = anyio.CapacityLimiter(self._limits.max_concurrent_checks)
        self._web_capacity = anyio.CapacityLimiter(self._limits.max_concurrent_web_checks)
        self._rejudging = anyio.CapacityLimiter(self._limits.max_concurrent_rejudgements)
        self._passes = KeyedLocks[MeetingId]()
        self._retries = _Retries(self._limits.retry_backoff_s, self._limits.max_retry_backoff_s)
        self._web_under_way = set[VerdictId]()
        """Verdicts already shown whose first web check isn't done: nobody else makes it."""

    async def check(self, utterance: Utterance) -> list[Verdict]:
        """Verdicts on the Utterance's Claims, stored and pushed; none for a meeting with neither
        Materials nor web checks, and none for the Agent's own answers.

        Never raises: a failed check only means fewer Verdicts, and is logged.
        """
        if utterance.id is None:
            raise ValueError("Only stored Utterances are checked")
        if utterance.by_agent:
            return []
        try:
            meeting_id = utterance.meeting_id
            if not (
                await self._materials.has_any(meeting_id) or await self._web_checks_on(meeting_id)
            ):
                return []
            with tracing.operation(
                "check-utterance", meeting_id=meeting_id, input=utterance.text
            ) as traced:
                verdicts = await self._check(utterance)
                traced.output({"verdicts": [_outcome(verdict) for verdict in verdicts]})
                return verdicts
        except Exception:
            log.exception("Couldn't check Utterance %s for Claims", utterance.id)
            return []

    async def _check(self, utterance: Utterance) -> list[Verdict]:
        verdicts: list[Verdict | None] = []

        async def finish(index: int, begun: _Begun) -> None:
            verdicts[index] = await self._first_published(begun)

        async with anyio.create_task_group() as web_checks:
            async with self._capacity:
                begun = await self._begin_claims(utterance, web_checks)
            verdicts.extend([None] * len(begun))
            for index, each in enumerate(begun):
                web_checks.start_soon(finish, index, each)
        return [verdict for verdict in verdicts if verdict is not None]

    async def _begin_claims(self, utterance: Utterance, web_checks: TaskGroup) -> list[_Begun]:
        """The Utterance's Claims, each judged against the Materials if it is judged now, with
        its web check running in `web_checks`."""
        context = await self._transcripts.preceding(utterance, self._limits.context_utterances)
        if not await self._gates.may_hold_claim(utterance, context):
            return []
        claims = await spot_claims(
            self._fast_model, utterance, context, max_claims=self._limits.max_claims
        )
        begun: list[_Begun | None] = [None] * len(claims)

        async def begin(index: int, claim: SpottedClaim) -> None:
            begun[index] = await self._begin_claim(utterance, claim, web_checks)

        async with anyio.create_task_group() as judging:
            for index, claim in enumerate(claims):
                judging.start_soon(begin, index, claim)
        return [each for each in begun if each is not None]

    async def _begin_claim(
        self, utterance: Utterance, claim: SpottedClaim, web_checks: TaskGroup
    ) -> _Begun:
        assert utterance.id is not None
        participants = await self._transcripts.participant_names(utterance.meeting_id)
        routing = await self._gates.route(claim.text, utterance, participants)
        verdict = Verdict(
            meeting_id=utterance.meeting_id,
            utterance_id=utterance.id,
            claim=claim.text,
            outcome=None,
            # Not checkable on the web still goes to the Materials, which may say otherwise.
            web_eligible=routing.web_eligible and routing.kind is not ClaimKind.NOT_CHECKABLE,
            specific=claim.specific,
        )
        # A Claim spotted after the call ended has no post-call pass left to wait for.
        if claim.specific or await self._phase_of(utterance.meeting_id) is MeetingPhase.OVER:
            return await self._begin(verdict, utterance.participant.name, web_checks)
        return _Begun(verdict)

    async def _first_published(self, begun: _Begun) -> Verdict | None:
        """The Verdict stored and pushed with both Findings, or, if the web takes longer than
        `web_grace_s`, with the Materials' one now and the web's once it is made."""
        verdict, web = begun.verdict, begun.web
        if web is not None:
            with anyio.move_on_after(self._limits.web_grace_s):
                await web.finding()
            if web.done:
                verdict, web = _with_finding(verdict, await web.finding()), None
        try:
            stored = await self._verdicts.store(verdict)
        except MeetingGoneError:
            log.info("Meeting %s was deleted while its Claims were checked", verdict.meeting_id)
            return None
        if web is None:
            return self._published(stored)
        assert stored.id is not None
        self._web_under_way.add(stored.id)
        try:
            self._published(stored)
            return await self._updated(stored, await web.finding())
        finally:
            self._web_under_way.discard(stored.id)

    async def _updated(self, stored: Verdict, web: Finding | None) -> Verdict:
        """`stored` with its late web Finding, whatever changed in it meanwhile (a Material
        purged, or Ready and judged again)."""
        current: Verdict | None = stored
        while web is not None and current is not None and current.finding(Source.WEB) is None:
            updated = await self._verdicts.replace(_with_finding(current, web), was=current)
            if updated is not None:
                return self._published(updated)
            assert stored.id is not None
            changed = await self._verdicts.get(stored.id)
            if changed == current:
                break  # Refused for a Material just purged, which `forget_material` handles.
            current = changed
        return current or stored

    async def judge_remaining(self, meeting_id: MeetingId) -> None:
        """The post-call pass: Claims without a number, date or named thing, judged now. A meeting
        deleted while live ends too, but nothing of it may then leave for a model or the web."""
        if await self._phase_of(meeting_id) is MeetingPhase.GONE:
            return
        async with self._passes.for_key(meeting_id):
            await self._rejudge_all(await self._verdicts.awaiting_judgement(meeting_id))

    async def recheck_after_indexing(self, meeting_id: MeetingId) -> None:
        """Claims found Unverifiable while a Material was Indexing, judged again now it is Ready."""
        async with self._passes.for_key(meeting_id):
            await self._rejudge_all(await self._verdicts.awaiting_indexing(meeting_id))

    async def forget_material(self, material_id: MaterialId) -> None:
        """A Material purged for good leaves no passage, quote or correction behind."""
        for verdict in await self._verdicts.forget_material(material_id):
            self._published(verdict)

    async def sweep(self) -> None:
        """Until cancelled: judge what was left behind, every `sweep_interval_s`."""
        while True:
            await anyio.sleep(self._limits.sweep_interval_s)
            try:
                await self.sweep_once()
            except Exception:
                log.exception("Couldn't sweep the Verifier's leftovers this round")

    async def sweep_once(self) -> None:
        for meeting_id in await self._verdicts.meetings_awaiting_judgement():
            if await self._phase_of(meeting_id) is MeetingPhase.OVER:
                await self.judge_remaining(meeting_id)
        # Normally done as the Materials turn Ready; this catches a recheck that was missed.
        for meeting_id in await self._verdicts.meetings_awaiting_indexing():
            phase = await self._phase_of(meeting_id)
            if phase is not MeetingPhase.GONE and not await self._materials.indexing(
                meeting_id, Audience.PANEL
            ):
                await self.recheck_after_indexing(meeting_id)
        await self._make_missing_findings()

    async def _make_missing_findings(self) -> None:
        since = datetime.now(UTC) - self._limits.retry_window
        missing = {
            verdict.id: verdict
            for verdict in await self._verdicts.missing_finding(since)
            if verdict.id is not None
        }
        self._retries.keep_only(set(missing))
        due: defaultdict[MeetingId, list[Verdict]] = defaultdict(list)
        for verdict in missing.values():
            if await self._due(verdict):
                due[verdict.meeting_id].append(verdict)
        for meeting_id, verdicts in due.items():
            async with self._passes.for_key(meeting_id):
                await self._rejudge_all(verdicts, missing_only=True)

    async def _due(self, verdict: Verdict) -> bool:
        """Whether a missing Finding of the Verdict is to be tried again now."""
        assert verdict.id is not None
        if verdict.id in self._web_under_way or not self._retries.due(verdict.id):
            return False
        if await self._phase_of(verdict.meeting_id) is MeetingPhase.GONE:
            return False
        return verdict.finding(Source.MATERIALS) is None or await self._web_wanted(verdict)

    async def _rejudge_all(
        self, verdicts: Sequence[Verdict], *, missing_only: bool = False
    ) -> None:
        async def rejudge(verdict: Verdict) -> None:
            async with self._rejudging:
                await self._rejudged(verdict, missing_only=missing_only)

        async with anyio.create_task_group() as rejudging:
            for verdict in verdicts:
                rejudging.start_soon(rejudge, verdict)

    async def _rejudged(self, verdict: Verdict, *, missing_only: bool = False) -> None:
        """Judged against its Sources again; with `missing_only`, only by those whose Finding
        couldn't be made before."""
        assert verdict.id is not None
        try:
            speaker = await self._transcripts.speaker_of(verdict.utterance_id)
            with tracing.operation(
                "judge-claim-again",
                meeting_id=verdict.meeting_id,
                input=verdict.claim,
                metadata={"missing_only": missing_only, "was": _outcome(verdict)},
            ) as traced:
                judged = await self._judged(verdict, speaker, missing_only=missing_only)
                traced.output({"outcome": _outcome(judged)})
            written = judged == verdict or await self._written(judged, was=verdict)
            # A refused write backs off too, or the next sweep would pay for the same again.
            if not written or (missing_only and await self._still_missing(judged)):
                self._retries.failed(verdict.id)
        except Exception:
            self._retries.failed(verdict.id)
            log.exception("Couldn't judge Verdict %s again", verdict.id)

    async def _written(self, judged: Verdict, *, was: Verdict) -> bool:
        """Stored and pushed, unless the Verdict changed meanwhile."""
        stored = await self._verdicts.replace(judged, was=was)
        if stored is None:
            log.info("Verdict %s changed while judged again; left as it is", was.id)
            return False
        self._published(stored)
        return True

    async def _still_missing(self, verdict: Verdict) -> bool:
        return verdict.finding(Source.MATERIALS) is None or (
            verdict.finding(Source.WEB) is None and await self._web_wanted(verdict)
        )

    async def _judged(self, verdict: Verdict, said_by: str, *, missing_only: bool) -> Verdict:
        """The Verdict its Findings, made in parallel, combine into."""
        begun = _Begun(verdict)
        async with anyio.create_task_group() as web_checks:
            begun = await self._begin(verdict, said_by, web_checks, missing_only=missing_only)
        if begun.web is None:
            return begun.verdict
        return _with_finding(begun.verdict, await begun.web.finding())

    async def _begin(
        self,
        verdict: Verdict,
        said_by: str,
        web_checks: TaskGroup,
        *,
        missing_only: bool = False,
    ) -> _Begun:
        """`verdict` with its Materials Finding, and its web check begun in `web_checks`. A web
        Finding already made is kept: only the Materials may have changed since."""
        # Ready can arrive before this Verdict exists, leaving only the sweep to retry it.
        indexing = await self._materials.indexing(verdict.meeting_id, Audience.PANEL)
        passages = await self._passages(verdict)
        web = None
        if (
            verdict.finding(Source.WEB) is None
            and verdict.id not in self._web_under_way
            and await self._web_wanted(verdict)
        ):
            web = _WebCheck()
            web_checks.start_soon(self._check_on_web, web, verdict, said_by, passages)
        materials = verdict.finding(Source.MATERIALS) if missing_only else None
        if materials is None and passages is not None:
            materials = await self._materials_finding(verdict, said_by, passages)
        settled = materials is not None and materials.outcome is not Outcome.UNVERIFIABLE
        awaiting = not settled and (
            indexing or await self._materials.indexing(verdict.meeting_id, Audience.PANEL)
        )
        judged = _combined(verdict, materials, verdict.finding(Source.WEB))
        return _Begun(replace(judged, awaiting_indexing=awaiting), web)

    async def _check_on_web(
        self,
        check: _WebCheck,
        verdict: Verdict,
        said_by: str,
        passages: Sequence[Passage] | None,
    ) -> None:
        # A Verdict judged before took its share then; a retry takes no more.
        first = verdict.outcome is None
        if first and self._web_share is not None and not self._web_share(verdict.meeting_id):
            log.warning("Meeting %s has used its share of web lookups", verdict.meeting_id)
            check.made(WEB_UNVERIFIABLE)
            return
        async with self._web_capacity:
            check.made(await self._web_finding(verdict, said_by, passages))

    async def _web_wanted(self, verdict: Verdict) -> bool:
        return verdict.web_eligible and await self._web_checks_on(verdict.meeting_id)

    async def _passages(self, verdict: Verdict) -> Sequence[Passage] | None:
        """The Materials' passages on the Claim; None if they couldn't be searched."""
        try:
            return await self._materials.search(verdict.meeting_id, Audience.PANEL, verdict.claim)
        except Exception:
            log.exception("Couldn't search the Materials of meeting %s", verdict.meeting_id)
            return None

    async def _materials_finding(
        self, verdict: Verdict, said_by: str, passages: Sequence[Passage]
    ) -> Finding | None:
        """None when it can't be made now (the model failed), so the sweep tries again."""
        try:
            return await judge(
                self._model,
                verdict.claim,
                said_by,
                passages[: self._limits.passages_judged],
                same_subject=self._gates.same_subject,
                min_quote_chars=self._limits.min_quote_chars,
            )
        except Exception:
            log.exception(
                "Couldn't judge a Claim against Materials in meeting %s", verdict.meeting_id
            )
            return None

    async def _web_finding(
        self, verdict: Verdict, said_by: str, passages: Sequence[Passage] | None
    ) -> Finding | None:
        """None when it can't be made now, so the sweep tries again: TinyFish or the model
        failed, or the Materials couldn't be searched to keep their proper nouns off the web."""
        if passages is None:
            return None
        try:
            names = [
                *await self._transcripts.participant_names(verdict.meeting_id),
                *(await self._private_names(verdict.meeting_id) if self._private_names else ()),
            ]
            return await web_finding(
                model=self._model,
                fast_model=self._fast_model,
                web=self._web,
                claim=verdict.claim,
                said_by=said_by,
                names=names,
                materials=[passage.text for passage in passages],
                limits=self._limits.web,
            )
        except Exception:
            log.exception("Couldn't check a Claim on the web in meeting %s", verdict.meeting_id)
            return None

    def _published(self, verdict: Verdict) -> Verdict:
        self._feed.publish(verdict.meeting_id, verdict)
        return verdict


def _outcome(verdict: Verdict) -> str:
    """For a trace: the outcome, or "pending" before one is reached."""
    return verdict.outcome.value if verdict.outcome else "pending"


def _with_finding(verdict: Verdict, web: Finding | None) -> Verdict:
    """`verdict` with the web Finding it lacked, if one could be made."""
    return verdict if web is None else _combined(verdict, verdict.finding(Source.MATERIALS), web)


def _combined(verdict: Verdict, materials: Finding | None, web: Finding | None) -> Verdict:
    """The Verdict on the Findings there are; one that couldn't be made is left out, never kept
    as Unverifiable, so it is known to be missing."""
    return replace(
        verdict,
        outcome=combined(
            Outcome.UNVERIFIABLE if materials is None else materials.outcome,
            None if web is None else web.outcome,
        ),
        findings=tuple(finding for finding in (materials, web) if finding is not None),
    )
