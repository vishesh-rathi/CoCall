"""Meeting Materials use cases: upload into the Knowledge Base, follow its indexing, share, search,
and the Trash (ADR 0010, ADR 0014).

Callers check access first (`meetings.Meetings.get_for`); this module knows nothing of who may see
a meeting, only of what each audience may draw on. `search` is the one way into the Knowledge
Base's passages, and so the boundary that keeps Internal Materials out of meeting answers, and
what the injection screen flagged out of every answer (ADR 0016): a page whole, or the passages
holding the sentences it found in one.
"""

import logging
import time
import uuid
from collections import Counter, OrderedDict
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary

import anyio

from app.core import tracing
from app.core.audit import retained_since
from app.core.locks import meeting_files
from app.core.rate_limit import RateLimiter
from app.llm import InjectionScreen, Model, ModelError
from app.materials.documents import Part
from app.materials.errors import TooManyUploadsError, UnreadableMaterialError
from app.materials.keyterms import (
    AGENT_KEYTERM,
    MAX_KEYTERM_CHARS,
    MAX_KEYTERMS,
    pick_keyterms,
)
from app.materials.knowledge_base import (
    Document,
    DocumentState,
    DocumentStatus,
    KnowledgeBase,
    KnowledgeBaseError,
)
from app.materials.model import (
    Audience,
    IndexState,
    Material,
    MaterialId,
    Passage,
    Sharing,
    holds_any,
)
from app.materials.reading import read_part_texts_safely, read_safely
from app.materials.repository import MaterialNotFoundError, MaterialRepository, citation_writes
from app.materials.safety import DEFAULT_MATERIAL_LIMITS, MaterialLimits, clean_filename
from app.privacy import POLICY, Check, Destination, Policy, may_go
from app.transcript.live import Change, Publisher
from app.transcript.model import MeetingId

log = logging.getLogger(__name__)

INDEXING_POLL_INTERVAL_S = 5.0
SCREEN_RETRY_S = 60.0
"""After the screen fails on a Material, the wait before trying it again."""
_SCREENED_AT_ONCE = 4
"""Materials screened at once, so a large one doesn't hold up every other meeting's."""
_SCREENED_AT_ONCE_PER_MEETING = 3
"""Fewer than all, so one meeting's large files leave room for another's."""
_UPLOADS_AT_ONCE = 8
"""Uploads held in memory and worked on at once, across meetings."""
_UPLOADS_AT_ONCE_PER_MEETING = 2
"""Fewer, so one meeting's many files don't hold up everyone else's."""
PASSAGE_SCREEN_TIMEOUT_S = 3.0
"""Longest wait for the screen's verdict on retrieved passages from a page it found sentences in,
which no flagged sentence was matched in."""
_PASSAGE_VERDICTS = 1_024
"""Verdicts on such passages kept, so a meeting asking around one page asks the screen once."""
_HOUR_S = 3_600.0

COULDNT_STORE = (
    "CoCall couldn't save this file just now. Delete it and upload it again in a minute."
)
COULDNT_UPDATE = (
    "CoCall couldn't update this file just now. Try again in a minute, or delete it and upload "
    "it again."
)
COULDNT_INDEX = (
    "CoCall couldn't read this file for answers. Delete it and upload it again; if that fails "
    "too, save it as a PDF and upload that."
)

type OnReady = Callable[[MeetingId], Awaitable[None]]
type OnPurged = Callable[[MaterialId], Awaitable[None]]
"""Told of each Material purged for good, so copies of its passages elsewhere go too."""


class MeetingMaterials:
    def __init__(
        self,
        repository: MaterialRepository,
        knowledge_base: KnowledgeBase,
        fast_model: Model,
        *,
        feed: Publisher[Change],
        limits: MaterialLimits = DEFAULT_MATERIAL_LIMITS,
        screen: InjectionScreen | None = None,
        policy: Policy = POLICY,
    ) -> None:
        """With `screen`, each Material's text is screened for instructions aimed at CoCall
        (`follow_screening`) before the meeting may draw on it; without, it counts as screened
        with nothing flagged. What the screen's own failure means is the `policy`'s. `feed`
        hears whenever what the meeting's Panels show of its Materials changed, indexing and
        screening in the background included."""
        self._repository = repository
        self._knowledge_base = knowledge_base
        self._fast_model = fast_model
        self._feed = feed
        self.limits = limits
        self._uploads = RateLimiter(limits.uploads_per_hour, _HOUR_S)
        self._purged_listeners: list[OnPurged] = []
        self._indexing_since: dict[MaterialId, float] = {}
        self._screen = screen
        self._policy = policy
        self._screen_failed_at: dict[MaterialId, float] = {}
        self._screening: dict[MaterialId, MeetingId] = {}
        """Being screened now, with each one's meeting."""
        self._screening_freed = anyio.Event()
        """Set when one is done, so the next starts at once."""
        self._storing: set[MaterialId] = set()
        """Uploads whose original isn't stored yet, so there is nothing to screen."""
        self._uploading = anyio.CapacityLimiter(_UPLOADS_AT_ONCE)
        self._uploading_to = WeakValueDictionary[MeetingId, anyio.CapacityLimiter]()
        self._passage_verdicts: OrderedDict[str, bool] = OrderedDict()

    def when_purged(self, listener: OnPurged) -> None:
        """`listener` hears of each Material purged for good, before its row goes; a failure
        leaves the Material to be purged again next round."""
        self._purged_listeners.append(listener)

    @asynccontextmanager
    async def turn_to_upload(self, meeting_id: MeetingId) -> AsyncGenerator[None]:
        """Held from reading an upload into memory until it is dealt with. The meeting's own
        turn comes first, so its uploads waiting for each other take up nobody else's."""
        own = self._uploading_to.get(meeting_id)
        if own is None:
            own = anyio.CapacityLimiter(_UPLOADS_AT_ONCE_PER_MEETING)
            self._uploading_to[meeting_id] = own
        # On behalf of a new object: one task may take several turns.
        turn = object()
        async with _place(own, turn), _place(self._uploading, turn):
            yield

    async def upload(
        self, meeting_id: MeetingId, *, filename: str, content: bytes, uploaded_by: str
    ) -> Material:
        """Read, split and store it, Internal, then send it to the Knowledge Base. Raises
        UnreadableMaterialError, or TooManyUploadsError past the uploader's hourly limit; a
        Knowledge Base failure leaves it stored as failed."""
        # Every check runs before anything is stored or any cloud service is paid for.
        uploader = uploaded_by.strip().casefold()
        if not self._uploads.try_acquire(uploader):
            log.warning("Refused an upload to meeting %s: too many this hour", meeting_id)
            raise TooManyUploadsError(self._uploads.retry_after(uploader))
        filename = clean_filename(filename)
        read = await read_safely(filename, content, self.limits)
        parts, text = read.parts, read.text
        keyterms = await self._keyterms(meeting_id, filename, text) if text else ()
        async with meeting_files.for_key(meeting_id):
            material_id = uuid.uuid4()
            # Before its row exists, so the screen never sees one without the other.
            self._storing.add(material_id)
            try:
                material = await self._repository.add(
                    id=material_id,
                    meeting_id=meeting_id,
                    filename=filename,
                    locations=[part.location for part in parts],
                    keyterms=keyterms,
                    uploaded_by=uploaded_by,
                    screened=self._screen is None,
                )
                stored = await self._stored(material, content, parts)
            finally:
                self._storing.discard(material_id)
            if not stored:
                material = await self._repository.failed(material, COULDNT_STORE)
        self._changed(meeting_id)
        return material

    def _changed(self, meeting_id: MeetingId) -> None:
        self._feed.publish(meeting_id, Change.MATERIALS)

    async def _stored(self, material: Material, content: bytes, parts: Sequence[Part]) -> bool:
        """Whether its file and its documents reached the Knowledge Base."""
        documents = [
            Document(id, _attributes(material), part.content, part.content_type)
            for id, part in zip(material.document_ids, parts, strict=True)
        ]
        try:
            await self._knowledge_base.store_original(material.id, content)
            self._storing.discard(material.id)
            await self._knowledge_base.ingest(documents)
        except Exception:
            log.exception("Couldn't send Material %s to the Knowledge Base", material.id)
            return False
        return True

    async def _keyterms(self, meeting_id: MeetingId, filename: str, text: str) -> tuple[str, ...]:
        """Never blocks the upload: without keyterms, speech-to-text is only less precise."""
        try:
            with tracing.operation(
                "pick-material-keyterms", meeting_id=meeting_id, metadata={"chars": len(text)}
            ):
                picked = await pick_keyterms(self._fast_model, text)
        except Exception:
            log.exception("Couldn't pick keyterms from %r; storing it without", filename)
            return ()
        # Presidio and detect-secrets are CPU-bound: off the event loop, like every other caller.
        return await anyio.to_thread.run_sync(_usable_keyterms, picked)

    async def of_meeting(self, meeting_id: MeetingId) -> list[Material]:
        return await self._repository.of_meeting(meeting_id)

    async def has_any(self, meeting_id: MeetingId) -> bool:
        return await self._repository.has_any(meeting_id)

    async def original_url(self, meeting_id: MeetingId, material_id: MaterialId) -> str:
        material = await self._repository.get(meeting_id, material_id)
        return await self._knowledge_base.original_url(material.id, material.filename)

    async def set_sharing(
        self, meeting_id: MeetingId, material_id: MaterialId, sharing: Sharing
    ) -> Material:
        """The new sharing counts for the meeting audience only once the Knowledge Base has it.

        The same sharing again changes nothing, unless sending it to the Knowledge Base failed
        last time: then it is sent again ("Try again"). A file that failed to store or index
        needs uploading again instead: its sharing is saved, and nothing is sent."""
        async with meeting_files.for_key(meeting_id):
            material = await self._repository.get(meeting_id, material_id)
            if material.sharing is sharing and not retryable(material):
                return material
            resend = material.state is not IndexState.FAILED or retryable(material)
            material = await self._repository.set_sharing(
                meeting_id, material_id, sharing, afresh=resend
            )
            if resend:
                material = await self._reingest(material)
        self._changed(meeting_id)
        return material

    async def search(
        self,
        meeting_id: MeetingId,
        audience: Audience,
        query: str,
        *,
        limit: int | None = None,
        among: Sequence[Material] | None = None,
    ) -> list[Passage]:
        """The passages of the meeting's Materials that `audience` may draw on, best first: at
        most `limit`, else `MaterialLimits.search_limit`. `among` is those of the meeting's
        Materials to search, all of them if not given.

        Only Materials our own records say `audience` may see are asked for, and every passage
        is checked against them again: AWS calls its own filtering no security boundary.
        """
        materials = await self.of_meeting(meeting_id) if among is None else among
        visible = {m.id: m for m in materials if m.visible_to(audience)}
        if not visible:
            return []
        chunks = await self._knowledge_base.retrieve(
            query,
            meeting_id=meeting_id,
            material_ids=visible.keys(),
            shareable_only=audience is Audience.MEETING,
            limit=limit or self.limits.search_limit,
        )
        if not chunks:
            return []
        # Deletions, sharing changes and screening may all finish while retrieval runs.
        visible = {
            m.id: m
            for m in await self.of_meeting(meeting_id)
            if m.id in visible and m.visible_to(audience)
        }
        passages: list[Passage] = []
        doubtful: list[Passage] = []
        for chunk in chunks:
            material_id, number = _parse_document_id(chunk.document_id)
            material = visible.get(material_id) if material_id else None
            if (
                material is None
                or not 1 <= number <= len(material.locations)
                or number in material.flagged
            ):
                continue
            found = material.passages.get(number, ())
            if found and holds_any(chunk.text, found):
                continue
            location = material.locations[number - 1]
            passage = Passage(material.id, material.filename, location, chunk.text)
            passages.append(passage)
            if found:
                doubtful.append(passage)
        if doubtful:
            kept = await self._still_kept(doubtful)
            passages = [p for p in passages if p in kept or p not in doubtful]
        return passages

    async def _still_kept(self, doubtful: Sequence[Passage]) -> list[Passage]:
        """Those of `doubtful`, passages of a page the screen found sentences in but holding none
        of them as matched, that the screen passes too. The Knowledge Base extracts a page in its
        own way, so a flagged sentence may read differently in its passage than in CoCall's own
        reading; screening the passage itself catches what matching missed."""
        unjudged = list(
            dict.fromkeys(p.text for p in doubtful if p.text not in self._passage_verdicts)
        )
        if unjudged and self._screen is not None:
            try:
                with anyio.fail_after(PASSAGE_SCREEN_TIMEOUT_S):
                    flags = await self._screen.flagged(unjudged)
            except (ModelError, TimeoutError) as error:
                log.warning("Couldn't screen retrieved passages: %s", type(error).__name__)
                if self._policy.fails_open(Check.INJECTION_SCREEN):
                    return list(doubtful)
                return [p for p in doubtful if self._passage_verdicts.get(p.text) is False]
            for text, flag in zip(unjudged, flags, strict=True):
                self._passage_verdicts[text] = flag
                if len(self._passage_verdicts) > _PASSAGE_VERDICTS:
                    self._passage_verdicts.popitem(last=False)
        return [p for p in doubtful if self._passage_verdicts.get(p.text) is False]

    async def indexing(self, meeting_id: MeetingId, audience: Audience) -> bool:
        """Whether a Material `audience` will be able to draw on is still going in."""
        return bool(await self.going_in(meeting_id, audience))

    async def going_in(self, meeting_id: MeetingId, audience: Audience) -> list[Material]:
        """The Materials `audience` will be able to draw on that are still being indexed, or for
        the meeting, still being screened."""
        return [m for m in await self.of_meeting(meeting_id) if m.going_in_for(audience)]

    async def follow_screening(self, interval_s: float) -> None:
        """Screen each unscreened Material's text, new uploads and those from before the screen
        alike, until cancelled. Without a screen, returns at once. Each is started as soon as
        there is room, never waiting for a round of others to finish."""
        if self._screen is None:
            return
        async with anyio.create_task_group() as screening:
            while True:
                self._screening_freed = anyio.Event()
                try:
                    # Those in hand when asked may be done by the time the answer comes.
                    in_hand = set(self._screening)
                    unscreened = await self._repository.unscreened()
                    still = {material.id for material in unscreened}
                    for done in self._screen_failed_at.keys() - still:
                        del self._screen_failed_at[done]
                    for material in self._next_to_screen(
                        [m for m in unscreened if m.id not in in_hand]
                    ):
                        self._screening[material.id] = material.meeting_id
                        screening.start_soon(self._screen_one, self._screen, material)
                except Exception:
                    log.exception("Couldn't look for Materials to screen")
                with anyio.move_on_after(interval_s):
                    await self._screening_freed.wait()

    def _next_to_screen(self, unscreened: Sequence[Material]) -> list[Material]:
        """As many as there is room for now, oldest first, one meeting never taking all of it."""
        now = time.monotonic()
        in_hand = Counter(self._screening.values())
        chosen: list[Material] = []
        for material in unscreened:
            if in_hand.total() >= _SCREENED_AT_ONCE:
                break
            failed_at = self._screen_failed_at.get(material.id)
            if (
                material.id in self._screening
                # Its file isn't stored yet.
                or material.id in self._storing
                # Nothing to draw on, and its file may not be stored; a retry indexes it again.
                or material.state is IndexState.FAILED
                or (failed_at is not None and now - failed_at < SCREEN_RETRY_S)
                or in_hand[material.meeting_id] >= _SCREENED_AT_ONCE_PER_MEETING
            ):
                continue
            in_hand[material.meeting_id] += 1
            chosen.append(material)
        return chosen

    async def _screen_one(self, screen: InjectionScreen, material: Material) -> None:
        try:
            await self._screen_material(screen, material)
        except Exception:
            log.exception("Couldn't screen Material %s", material.id)
            self._screen_failed_at[material.id] = time.monotonic()
        finally:
            del self._screening[material.id]
            self._screening_freed.set()

    async def _screen_material(self, screen: InjectionScreen, material: Material) -> None:
        try:
            flagged, passages = await self._screened(screen, material)
        except (ModelError, KnowledgeBaseError, UnreadableMaterialError) as error:
            log.warning("Couldn't screen Material %s: %s", material.id, type(error).__name__)
            if not self._policy.fails_open(Check.INJECTION_SCREEN):
                self._screen_failed_at[material.id] = time.monotonic()
                return
            flagged, passages = frozenset[int](), dict[int, tuple[str, ...]]()
        self._screen_failed_at.pop(material.id, None)
        await self._repository.record_screen(material.id, flagged, passages)
        self._changed(material.meeting_id)
        if flagged or passages:
            log.warning(
                "Material %s has %d documents, and passages in %d more, that read as "
                "instructions to CoCall; they're left out of answers",
                material.id,
                len(flagged),
                len(passages),
            )

    async def _screened(
        self, screen: InjectionScreen, material: Material
    ) -> tuple[frozenset[int], Mapping[int, tuple[str, ...]]]:
        """Read from the stored original: the numbers of its documents the screen flags whole,
        and the sentences it found in each one flagged in part."""
        content = await self._knowledge_base.original(material.id)
        texts = await read_part_texts_safely(material.filename, content, self.limits)
        with tracing.operation(
            "screen-material", meeting_id=material.meeting_id, metadata={"parts": len(texts)}
        ):
            flags = await screen.flagged(texts)
            whole: set[int] = set()
            passages: dict[int, tuple[str, ...]] = {}
            for n, (text, flag) in enumerate(zip(texts, flags, strict=True), start=1):
                if not flag:
                    continue
                if found := await screen.passages(text):
                    passages[n] = found
                else:
                    whole.add(n)
        return frozenset(whole), passages

    async def follow_indexing(self, on_ready: OnReady, interval_s: float) -> None:
        """Move each Indexing Material to Ready or Failed as the Knowledge Base reports, until
        cancelled; `on_ready` hears of each meeting with a Material newly Ready."""
        while True:
            await anyio.sleep(interval_s)
            try:
                ready = await self.poll_indexing()
            except Exception:
                log.exception("Couldn't follow indexing this round")
                continue
            for meeting_id in ready:
                try:
                    await on_ready(meeting_id)
                except Exception:
                    log.exception("Couldn't act on meeting %s's Materials being ready", meeting_id)

    async def poll_indexing(self) -> set[MeetingId]:
        """The meetings with a Material newly Ready. One Material whose status can't be read is
        left for the next round, without holding up the others."""
        ready: set[MeetingId] = set()
        indexing = await self._repository.indexing()
        still = {material.id for material in indexing}
        for gone in self._indexing_since.keys() - still:
            del self._indexing_since[gone]
        for material in indexing:
            # The same document ids are reused on sharing changes. Until ingestion
            # returns, their status can still describe the old index.
            lock = meeting_files.for_key(material.meeting_id)
            if lock.locked():
                continue
            try:
                async with lock:
                    current = await self._repository.get(material.meeting_id, material.id)
                    if current.state is IndexState.INDEXING and await self._follow(current):
                        ready.add(material.meeting_id)
            except MaterialNotFoundError:
                continue
            except Exception:
                log.exception("Couldn't follow Material %s's indexing this round", material.id)
        return ready

    async def _follow(self, material: Material) -> bool:
        """Whether the Material became Ready."""
        since = self._indexing_since.setdefault(material.id, time.monotonic())
        try:
            statuses = await self._knowledge_base.statuses(material.document_ids)
        except KnowledgeBaseError:
            log.warning("Couldn't read indexing status for Material %s", material.id, exc_info=True)
            statuses = dict[str, DocumentStatus]()
        states = [statuses[id] for id in material.document_ids if id in statuses]
        failed = next((s for s in states if s.state is DocumentState.FAILED), None)
        if failed is not None:
            # AWS's reason is for us, not the uploader.
            log.warning("Material %s failed indexing: %s", material.id, failed.reason)
            await self._finish(material, IndexState.FAILED, COULDNT_INDEX)
            return False
        if len(states) == len(material.locations) and all(
            s.state is DocumentState.INDEXED for s in states
        ):
            return await self._finish(material, IndexState.READY)
        if time.monotonic() - since >= self.limits.indexing_deadline_s:
            log.warning("Material %s wasn't indexed in time; reporting it as failed", material.id)
            await self._finish(material, IndexState.FAILED, COULDNT_INDEX)
        return False

    async def _finish(
        self, material: Material, state: IndexState, failure: str | None = None
    ) -> bool:
        """Whether it was still Indexing, so this ended it."""
        finished = await self._repository.finish_indexing(material, state, failure)
        if finished:
            self._changed(material.meeting_id)
        return finished

    async def keyterms(self, meeting_id: MeetingId) -> list[str]:
        """At most `MAX_KEYTERMS` for the meeting: the Agent's name first, then taken from each
        Material in turn so a long list from one doesn't crowd out the others."""
        chosen: dict[str, str] = {AGENT_KEYTERM.casefold(): AGENT_KEYTERM}
        per_material = await self._repository.keyterms(meeting_id)
        for rank in range(max((len(terms) for terms in per_material), default=0)):
            for terms in per_material:
                if rank < len(terms) and len(chosen) < MAX_KEYTERMS:
                    chosen.setdefault(terms[rank].casefold(), terms[rank])
        return list(chosen.values())

    # The Trash (ADR 0014).

    async def delete(
        self, meeting_id: MeetingId, material_id: MaterialId, *, by: str, permanently: bool = False
    ) -> None:
        """Out of every answer at once, then in the Trash; or purged now, `permanently`."""
        async with meeting_files.for_key(meeting_id):
            material = await self._repository.get(
                meeting_id, material_id, include_deleted=permanently
            )
            if permanently:
                await self._purge(material, by=by)
                return
            # Our own records keep it out of every answer, whatever the Knowledge Base does next.
            async with citation_writes.for_key(meeting_id):
                material = await self._repository.mark_deleted(material, by=by)
            self._changed(meeting_id)
            await self._withdraw_or_owe(material)

    async def trashed(self, meeting_id: MeetingId) -> list[Material]:
        """What can still be restored; for what nothing may cite, see `deleted_ids`."""
        return await self._repository.trashed(meeting_id, since=retained_since())

    async def deleted_ids(self, meeting_id: MeetingId) -> set[MaterialId]:
        """Every deleted Material, restorable or waiting for its purge: none may be cited."""
        return await self._repository.deleted_ids(meeting_id)

    async def restore(self, meeting_id: MeetingId, material_id: MaterialId) -> Material:
        async with meeting_files.for_key(meeting_id):
            restored = await self._repository.restore(
                meeting_id, material_id, trashed_since=retained_since()
            )
            restored = await self._reingest(restored)
        self._changed(meeting_id)
        return restored

    async def withdraw_meeting(self, meeting_id: MeetingId) -> None:
        """A deleted meeting's Materials out of the Knowledge Base; rows stay for a restore. One
        that can't be withdrawn now is tried again by `purge_expired`."""
        for material in await self._repository.owe_withdrawal(meeting_id):
            await self._withdraw_or_owe(material)

    async def restore_meeting(self, meeting_id: MeetingId) -> None:
        for material in await self.of_meeting(meeting_id):
            await self._reingest(await self._repository.reindexing(meeting_id, material.id))

    async def erase_meeting(self, meeting_id: MeetingId) -> None:
        """A purged meeting's files, for good; its rows go with the meeting's, which was
        withdrawn first (`withdraw_meeting`)."""
        for material in await self._repository.every(meeting_id):
            await self._withdraw(material, already=not material.withdrawal_owed)
            await self._knowledge_base.erase(material.id)

    async def purge_expired(self) -> None:
        await self._withdraw_owed()
        for material in await self._repository.expired(retained_since()):
            try:
                async with meeting_files.for_key(material.meeting_id):
                    await self._purge(material, by=None)
            except Exception:
                log.exception("Couldn't purge Material %s; trying again next round", material.id)

    async def _withdraw_owed(self) -> None:
        for material in await self._repository.owing_withdrawal():
            async with meeting_files.for_key(material.meeting_id):
                # Restored meanwhile, it belongs in the Knowledge Base again.
                if await self._repository.still_owes_withdrawal(material.id):
                    await self._withdraw_or_owe(material)

    async def _withdraw_or_owe(self, material: Material) -> None:
        """Its documents out of the Knowledge Base; still owed if that fails."""
        try:
            await self._knowledge_base.withdraw(material.document_ids)
            await self._repository.withdrawn(material.id)
        except Exception:
            log.warning(
                "Couldn't withdraw Material %s; trying again later", material.id, exc_info=True
            )

    async def _withdraw(self, material: Material, *, already: bool) -> None:
        """Its documents out of the Knowledge Base before its files go. Withdrawn `already` (at
        the delete), it is withdrawn again all the same: an upload still being ingested then
        put them back after, and once the files are erased nothing would find them. That second
        withdraw never holds up the purge."""
        try:
            await self._knowledge_base.withdraw(material.document_ids)
        except Exception:
            if not already:
                raise
            log.warning(
                "Couldn't withdraw Material %s again before purging it", material.id, exc_info=True
            )

    async def _purge(self, material: Material, *, by: str | None) -> None:
        already = material.deleted_at is not None and not material.withdrawal_owed
        await self._withdraw(material, already=already)
        await self._knowledge_base.erase(material.id)
        # Before the row goes, so a failure leaves the Material to be purged again next round.
        async with citation_writes.for_key(material.meeting_id):
            for listener in self._purged_listeners:
                await listener(material.id)
            await self._repository.remove(material.id, by=by)
        self._changed(material.meeting_id)

    async def _reingest(self, material: Material) -> Material:
        """Its stored documents ingested again, with its current attributes."""
        self._indexing_since.pop(material.id, None)
        documents = [Document(id, _attributes(material)) for id in material.document_ids]
        try:
            await self._knowledge_base.ingest(documents)
        except KnowledgeBaseError:
            log.exception("Couldn't ingest Material %s again", material.id)
            return await self._repository.failed(material, COULDNT_UPDATE)
        return material


@asynccontextmanager
async def _place(limiter: anyio.CapacityLimiter, holder: object) -> AsyncGenerator[None]:
    await limiter.acquire_on_behalf_of(holder)
    try:
        yield
    finally:
        limiter.release_on_behalf_of(holder)


def retryable(material: Material) -> bool:
    """Whether setting its sharing again may mend it: sending the sharing to the Knowledge Base
    failed, not storing or reading the file."""
    return material.state is IndexState.FAILED and material.failure == COULDNT_UPDATE


def _attributes(material: Material) -> dict[str, str | bool]:
    return {
        "meeting_id": str(material.meeting_id),
        "material_id": str(material.id),
        "shareable": material.sharing is Sharing.SHAREABLE,
    }


def _parse_document_id(document_id: str) -> tuple[MaterialId | None, int]:
    material, _, number = document_id.rpartition("/")
    try:
        return uuid.UUID(material), int(number)
    except ValueError:
        return None, 0


def _usable_keyterms(terms: Sequence[str]) -> tuple[str, ...]:
    """At most `MAX_KEYTERMS` distinct terms of a usable length, none of them an identifier, a
    credential or what one was withheld as: keyterms go to Sarvam in the stream's URL, and the
    model picking them saw (and so may return) the placeholders of the Material's identifiers,
    which come back as the values (ADR 0017)."""
    usable: dict[str, str] = {}
    for term in terms:
        cleaned = " ".join(term.split())
        if not 0 < len(cleaned) <= MAX_KEYTERM_CHARS:
            continue
        if not may_go(cleaned, Destination.KEYTERMS):
            continue
        usable.setdefault(cleaned.casefold(), cleaned)
    return tuple(usable.values())[:MAX_KEYTERMS]
