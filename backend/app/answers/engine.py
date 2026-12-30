"""The Q&A engine: answers from the Transcript so far and the passages of Materials retrieved for
the question (ADR 0010). Only what the audience may see is ever retrieved, so no question can
draw out the rest. A public fact none of that holds may be looked up on the web, in a meeting
with Web checks on, and an answer for the whole meeting is screened before it goes out
(ADR 0016).

What the model is told is in `prompts`, what an answer may rest on in `gathered`, and how a spoken
answer is streamed in `spoken`."""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial

from pydantic import BaseModel, Field

from app.answers import prompts
from app.answers.gathered import Gathered
from app.answers.guardrails import screened
from app.answers.moderation import DECLINED, Moderation
from app.answers.prompts import MEETING_ANSWER_CHARS, Exchange
from app.answers.refusals import USE_THE_CARD, artifact_refusal
from app.answers.spoken import spoken_text
from app.answers.web import WebLookup, WebSource, web_id, web_results
from app.core.chat import SpokenReply, fit_chat
from app.core.meeting_lookups import MeetingFlag, OwnerName, OwnersSide, PrivateNames, WebShare
from app.llm import Model, ModelError, StreamingModel
from app.materials import Audience, KnowledgeBaseError, Material, MeetingMaterials, Passage
from app.transcript.model import MeetingId
from app.transcript.repository import TranscriptRepository

log = logging.getLogger(__name__)

STILL_INDEXING = (
    "Some of this meeting's Materials are still being indexed, so ask again in a minute."
)
"""Said after a Panel answer that didn't find what was asked."""
MORE_SOON = "I may have more on this in a minute, so please ask me again then."
"""The same in the meeting, where nobody is told that there are Materials."""
NOT_SAYABLE = "I don't have that to hand, sorry."
"""What the meeting reads when every sentence of an answer was screened out."""
COULDNT_SEARCH = "(A web search wasn't possible for this question. Answer without it.)"

ANSWER_OUTPUT_TOKENS = 5_000
"""Room for the longest answer allowed, a 350-word summary, in an Indic script, which takes
several times the tokens of English: cut short, the reply is no valid answer at all."""


_TRIAL_QUESTION = "What has been agreed so far?"


@dataclass(frozen=True, slots=True)
class AnswerLimits:
    transcript_chars: int = 200_000
    """The most recent Transcript a Panel answer reads; earlier lines are left out past this."""
    meeting_transcript_chars: int = 80_000
    """The same for an answer to the whole meeting (chat or voice). Anyone in the call can ask,
    up to the Invocation rate, so this bounds what a hostile participant can spend a minute
    (security review F2); the recent part of the call is what such questions are about."""


DEFAULT_ANSWER_LIMITS = AnswerLimits()


@dataclass(frozen=True, slots=True)
class Answer:
    text: str
    found: bool
    """False when the sources didn't hold the answer and `text` says so."""
    from_transcript: bool = False
    """The answer rests on what was said in the call."""
    citations: tuple[Passage, ...] = ()
    """The retrieved passages the answer rests on."""
    web_sources: tuple[WebSource, ...] = ()
    """The web pages the answer rests on, when it was looked up."""

    @property
    def materials(self) -> tuple[str, ...]:
        """The names of the Materials the answer rests on."""
        return tuple(dict.fromkeys(citation.filename for citation in self.citations))


class _ModelAnswer(BaseModel):
    answer: str
    found: bool
    from_transcript: bool
    passages: list[str]
    # Required in the request all the same: strict structured output requires every field.
    web_query: str = ""
    web_results: list[str] = Field(default_factory=list[str])
    artifact_request: bool = False
    """The question asks for a document, deck or spreadsheet: refused with fixed wording, so
    the refusal never depends on the model's (ADR 0019)."""


class _SearchQuery(BaseModel):
    query: str


type Searching = Callable[[], Awaitable[None]]
"""Told when an answer starts looking something up on the web, so the asker can hear or read
that it's on its way."""


class Answers:
    def __init__(
        self,
        model: Model,
        fast_model: Model,
        transcripts: TranscriptRepository,
        materials: MeetingMaterials,
        limits: AnswerLimits = DEFAULT_ANSWER_LIMITS,
        *,
        voice_model: StreamingModel | None = None,
        meeting_model: Model | None = None,
        web: WebLookup | None = None,
        web_allowed: MeetingFlag | None = None,
        private_names: PrivateNames | None = None,
        moderation: Moderation | None = None,
        web_share: WebShare | None = None,
        owner_name: OwnerName | None = None,
        owners_side: OwnersSide | None = None,
    ) -> None:
        """`model` writes answers for the Owner's side; `meeting_model`, if given, those for the
        whole meeting, restoring only what it may hear (ADR 0024). `voice_model` writes spoken
        answers; without one, `spoken` fails. Without `web` and
        `web_allowed`, answers never use the web; a web query naming a participant, or anyone
        in `private_names`, is refused. `moderation` judges what is asked and said for the
        whole meeting; without it, only the guardrails do. `web_share` takes each lookup from
        the meeting's share of the day's web allowance; past it, answers don't search.
        `owner_name` names whose team may request Artifacts when one is asked for in the
        meeting; without it, the host's. Once `owners_side` marks anyone, only their lines back
        a figure said to the meeting; until then, and without it, anyone's but the asker's."""
        self._model = model
        self._meeting_model = meeting_model or model
        self._voice_model = voice_model
        self._fast_model = fast_model
        self._transcripts = transcripts
        self._materials = materials
        self._limits = limits
        self._web = web
        self._web_allowed = web_allowed
        self._private_names = private_names
        self._moderation = moderation
        self._web_share = web_share
        self._owner_name = owner_name
        self._owners_side = owners_side

    async def _refusal(self, meeting_id: MeetingId, language: str | None = None) -> str:
        """The refusal of an Artifact request made in the meeting (`refusals`)."""
        owner: str | None = None
        if self._owner_name is not None:
            try:
                owner = await self._owner_name(meeting_id)
            except Exception:
                log.warning("Couldn't name meeting %s's Owner", meeting_id, exc_info=True)
        return artifact_refusal(owner, language)

    async def answer(
        self,
        meeting_id: MeetingId,
        question: str,
        audience: Audience,
        *,
        asked_by: str,
        asker: str | None = None,
        history: Sequence[Exchange] = (),
        on_searching: Searching | None = None,
    ) -> Answer:
        """Raises ModelError if the model can't answer. `asked_by` names the asker; `asker` is
        their participant key, when they are in the call, which (unlike a name, which anyone can
        change) identifies them to moderation and the guardrails. `history` is the conversation
        so far, oldest first, for reading `question` as a follow-up; `on_searching` is told if
        the answer looks something up on the web first."""
        meeting_wide = audience is Audience.MEETING
        gathered = await self._gathered(
            meeting_id, audience, question, asked_by=asked_by, asker=asker, history=history
        )
        if gathered is None:
            return Answer(text=DECLINED, found=False)
        answer, found_online = await self._written(
            gathered, audience, history, on_searching=on_searching
        )
        if answer.artifact_request:
            log.info("Refused an Artifact request asked in meeting %s", meeting_id)
            refusal = await self._refusal(meeting_id) if meeting_wide else USE_THE_CARD
            return Answer(text=refusal, found=False)
        # Also as it was before the search: indexing may have finished since, too late for it.
        indexing = not answer.found and (
            gathered.indexing or await self._materials.indexing(meeting_id, audience)
        )
        cited, used = _rests_on(answer, gathered.passages, found_online)
        text = answer.answer.strip()
        if meeting_wide:
            text = _for_meeting(text, gathered, found_online, cited, used, more_soon=indexing)
            if not await self._may_go_out(gathered, text):
                return Answer(text=DECLINED, found=False)
        elif indexing:
            text = f"{text} {STILL_INDEXING}".strip()
        return Answer(
            text=text,
            found=answer.found,
            from_transcript=answer.found and answer.from_transcript,
            citations=cited,
            web_sources=used,
        )

    async def _written(
        self,
        gathered: Gathered,
        audience: Audience,
        history: Sequence[Exchange],
        *,
        on_searching: Searching | None,
    ) -> tuple[_ModelAnswer, list[WebSource]]:
        """The model's answer, written again from the web if it asked to look something up, and
        the pages it then had."""
        if audience is Audience.MEETING:
            model, rules = self._meeting_model, prompts.IN_MEETING
            transcript_chars = self._limits.meeting_transcript_chars
        else:
            model, rules = self._model, prompts.IN_PANEL
            transcript_chars = self._limits.transcript_chars
        prompt = prompts.answer_prompt(gathered, history, transcript_chars=transcript_chars)
        answer = await model.answer(
            task="answer-question",
            system=prompts.ROLE + (prompts.WEB_OFFER if gathered.web else "") + rules,
            prompt=prompt,
            schema=_ModelAnswer,
            max_output_tokens=ANSWER_OUTPUT_TOKENS,
        )
        if answer.artifact_request or not (gathered.web and answer.web_query.strip()):
            return answer, []
        looked_up, found_online = await self._look_up(
            gathered, on_searching, answer.web_query, fetch=True
        )
        answer = await model.answer(
            task="answer-question-from-web",
            system=prompts.ROLE + prompts.WEB_FOUND + rules,
            prompt=looked_up + prompt,
            schema=_ModelAnswer,
            max_output_tokens=ANSWER_OUTPUT_TOKENS,
        )
        return answer, found_online

    async def _may_go_out(self, gathered: Gathered, text: str) -> bool:
        """Whether a chat answer passes moderation and what it was written from is still
        shared; raises ModelError if moderation can't tell."""
        return await self._may_post(
            gathered.meeting_id, gathered.question, text
        ) and await self._still_shared(gathered.meeting_id, gathered.passages)

    async def _still_shared(self, meeting_id: MeetingId, passages: Sequence[Passage]) -> bool:
        # Even uncited passages influenced the model. Recheck them after generation.
        if not passages:
            return True
        current = await self._materials.of_meeting(meeting_id)
        shared = {m.id for m in current if m.visible_to(Audience.MEETING)}
        return all(p.material_id in shared for p in passages)

    async def get_ready(self, meeting_id: MeetingId) -> None:
        """Read what a spoken answer reads, for nobody: opening the connections to the database
        and the Knowledge Base takes seconds, which the first to ask would wait. Never raises."""
        try:
            await self._gather(
                meeting_id,
                Audience.MEETING,
                _TRIAL_QUESTION,
                asked_by="",
                asker=None,
                history=(),
            )
        except Exception:
            log.warning("Couldn't get ready to answer in meeting %s", meeting_id, exc_info=True)

    async def spoken(
        self,
        meeting_id: MeetingId,
        question: str,
        *,
        asked_by: str,
        asker: str | None = None,
        language: str | None,
        max_chars: int,
        on_searching: Searching | None = None,
    ) -> SpokenReply:
        """An answer to a question asked aloud, for everyone in the call (`Audience.MEETING`):
        the sources are gathered first, then the answer's text is yielded as it is written,
        plain and short, in the asker's language, each sentence screened (`guardrails`). If the
        model asks to look something up, `on_searching` is told, the web is searched and the
        answer is written again from what it found. Raises ModelError, before or while
        yielding.

        The asker is waiting, so the answer is written while the question is still being judged;
        nothing of it is yielded, nor anything looked up, until the judge allows it."""
        if self._voice_model is None:
            raise ModelError("No model is configured for spoken answers")
        judged = self._judging(meeting_id, asked_by, question, asker=asker)
        try:
            gathered = await self._gather(
                meeting_id, Audience.MEETING, question, asked_by=asked_by, asker=asker, history=()
            )
        except BaseException:
            if judged is not None:
                judged.cancel()
            raise
        if judged is not None and judged.done() and not await judged:
            return SpokenReply(_said(DECLINED))
        text: AsyncIterator[str] = spoken_text(
            self._voice_model,
            gathered,
            prompts.answer_prompt(gathered, transcript_chars=self._limits.meeting_transcript_chars),
            system=partial(prompts.spoken_system, language, max_chars),
            look_up=partial(self._look_up_if_allowed, judged, gathered, on_searching),
            refusal=partial(self._refusal, meeting_id, language),
        )
        if self._moderation is not None:
            text = self._moderation.said_aloud(meeting_id, question, text, unjudged=NOT_SAYABLE)
        if judged is not None:
            text = _once_allowed(judged, text)
        return SpokenReply(text, partial(self._still_shared, meeting_id, gathered.passages))

    async def _gathered(
        self,
        meeting_id: MeetingId,
        audience: Audience,
        question: str,
        *,
        asked_by: str,
        asker: str | None,
        history: Sequence[Exchange] = (),
    ) -> Gathered | None:
        """What an answer may rest on, gathered while a question for the whole meeting is
        judged; None if moderation declines it. The judge starts first, before even a
        follow-up is rewritten as a search query, and a decline stops the gathering there."""
        judged = (
            self._judging(meeting_id, asked_by, question, asker=asker)
            if audience is Audience.MEETING
            else None
        )
        gathering = asyncio.create_task(
            self._gather(
                meeting_id, audience, question, asked_by=asked_by, asker=asker, history=history
            )
        )
        try:
            if judged is not None:
                await asyncio.wait((judged, gathering), return_when=asyncio.FIRST_COMPLETED)
                if not await judged:
                    return None
            return await gathering
        finally:
            # Cancelled, not leaked, if the question was declined or gathering failed.
            for task in (judged, gathering):
                if task is not None:
                    task.cancel()

    def _judging(
        self, meeting_id: MeetingId, asked_by: str, question: str, *, asker: str | None
    ) -> asyncio.Task[bool] | None:
        """Whether moderation lets a question for the whole meeting be answered."""
        if self._moderation is None:
            return None
        return asyncio.create_task(
            self._moderation.allows_question(meeting_id, asked_by, question, asker=asker)
        )

    async def _look_up_if_allowed(
        self,
        judged: asyncio.Task[bool] | None,
        gathered: Gathered,
        on_searching: Searching | None,
        query: str,
    ) -> tuple[str, list[WebSource]]:
        if judged is not None and not await asyncio.shield(judged):
            return COULDNT_SEARCH + "\n\n", []  # What is written from here is never said.
        return await self._look_up(gathered, on_searching, query, fetch=False)

    async def _gather(
        self,
        meeting_id: MeetingId,
        audience: Audience,
        question: str,
        *,
        asked_by: str,
        asker: str | None,
        history: Sequence[Exchange],
    ) -> Gathered:
        """Everything is read at once: each read is several round trips to the database, and in a
        call someone is waiting."""
        (
            (passages, searched, indexing),
            transcript,
            (web, names),
            owners_side,
        ) = await asyncio.gather(
            self._from_materials(meeting_id, audience, question, history),
            self._transcripts.transcript(meeting_id),
            self._web_terms(meeting_id),
            self._marked_owners_side(meeting_id),
        )
        return Gathered(
            meeting_id=meeting_id,
            question=question,
            asked_by=asked_by,
            asker=asker,
            transcript=transcript,
            passages=passages,
            searched=searched,
            indexing=indexing,
            web=web,
            withheld_names=names,
            owners_side=owners_side,
        )

    async def _from_materials(
        self,
        meeting_id: MeetingId,
        audience: Audience,
        question: str,
        history: Sequence[Exchange],
    ) -> tuple[list[Passage], bool, bool]:
        """What the audience may see that bears on the question, whether it could be searched,
        and whether more is still going in: told from the same read, so nothing that finishes
        meanwhile is missed by both."""
        query, materials = await asyncio.gather(
            self._search_query(question, history), self._materials.of_meeting(meeting_id)
        )
        passages, searched = await self._passages(meeting_id, audience, query, materials)
        return passages, searched, any(m.going_in_for(audience) for m in materials)

    async def _web_terms(self, meeting_id: MeetingId) -> tuple[bool, Sequence[str]]:
        """Whether the answer may use the web, and the names no query may then carry."""
        if self._private_names is None:
            return await self._may_use_web(meeting_id), ()
        web, names = await asyncio.gather(
            self._may_use_web(meeting_id), self._private_names(meeting_id)
        )
        return web, names if web else ()

    async def _marked_owners_side(self, meeting_id: MeetingId) -> frozenset[str]:
        return await self._owners_side(meeting_id) if self._owners_side else frozenset()

    async def _look_up(
        self, gathered: Gathered, on_searching: Searching | None, query: str, *, fetch: bool
    ) -> tuple[str, list[WebSource]]:
        """What the web says for the model's `query`, as a prompt preamble, and the pages it came
        from."""
        meeting_id = gathered.meeting_id
        safe = gathered.safe_query(query)
        if safe is None:
            log.warning("Guardrail: a web query for meeting %s wasn't private-safe", meeting_id)
            return COULDNT_SEARCH + "\n\n", []
        if self._web_share is not None and not self._web_share(meeting_id):
            log.warning("Meeting %s has used its share of today's web lookups", meeting_id)
            return COULDNT_SEARCH + "\n\n", []
        if on_searching is not None:
            await on_searching()
        found = await self._web.look_up(safe, fetch=fetch) if self._web else []
        return web_results(found, safe), found

    async def _may_post(self, meeting_id: MeetingId, question: str, text: str) -> bool:
        """Whether moderation lets a chat answer go out; raises ModelError if it can't tell."""
        if self._moderation is None or text == NOT_SAYABLE:
            return True
        return await self._moderation.allows_answer(meeting_id, question, text)

    async def _may_use_web(self, meeting_id: MeetingId) -> bool:
        if self._web is None or self._web_allowed is None:
            return False
        try:
            return await self._web_allowed(meeting_id)
        except Exception:
            log.warning("Couldn't tell if meeting %s allows the web", meeting_id, exc_info=True)
            return False

    async def _passages(
        self,
        meeting_id: MeetingId,
        audience: Audience,
        query: str,
        materials: Sequence[Material],
    ) -> tuple[list[Passage], bool]:
        """What the audience may see that bears on `query`, and whether it could be searched."""
        try:
            found = await self._materials.search(meeting_id, audience, query, among=materials)
            return found, True
        except KnowledgeBaseError:
            # The Transcript can still answer; the model is told the Materials weren't searched.
            log.warning("Materials unsearchable for meeting %s; answering without", meeting_id)
            return [], False

    async def _search_query(self, question: str, history: Sequence[Exchange]) -> str:
        """The question as a query that stands on its own; it already does without history."""
        if not history:
            return question
        try:
            answer = await self._fast_model.answer(
                task="rewrite-search-query",
                system=prompts.SEARCH_QUERY,
                prompt=prompts.follow_up_prompt(question, history),
                schema=_SearchQuery,
                max_output_tokens=200,
            )
        except ModelError:
            log.warning("Couldn't rewrite a follow-up as a search query", exc_info=True)
            return question
        return answer.query.strip() or question


async def _said(text: str) -> AsyncIterator[str]:
    yield text


async def _once_allowed(
    judged: asyncio.Task[bool], text: AsyncIterator[str]
) -> AsyncGenerator[str]:
    """`text`, read from the start but yielded only once `judged` allows the question; if it
    doesn't, `DECLINED` alone."""
    first = asyncio.ensure_future(anext(text, None))
    try:
        if not await judged:
            yield DECLINED
            return
        said = await first
        while said is not None:
            yield said
            said = await anext(text, None)
    finally:
        judged.cancel()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        aclose = getattr(text, "aclose", None)
        if aclose is not None:
            await aclose()


def _rests_on(
    answer: _ModelAnswer, passages: Sequence[Passage], found_online: Sequence[WebSource]
) -> tuple[tuple[Passage, ...], tuple[WebSource, ...]]:
    """The passages and pages the answer cites, of those really retrieved: a model can make up
    an id."""
    if not answer.found:
        return (), ()
    retrieved = {prompts.passage_id(n): p for n, p in enumerate(passages, 1)}
    cited = tuple(dict.fromkeys(retrieved[i] for i in answer.passages if i in retrieved))
    online = {web_id(n): source for n, source in enumerate(found_online, 1)}
    used = tuple(dict.fromkeys(online[i] for i in answer.web_results if i in online))
    return cited, used


def _for_meeting(
    text: str,
    gathered: Gathered,
    found_online: Sequence[WebSource],
    cited: Sequence[Passage],
    used: Sequence[WebSource],
    *,
    more_soon: bool,
) -> str:
    """Screened (`guardrails`), naming the Materials (and page) and websites it rests on, in one
    chat message; `more_soon` ends it with `MORE_SOON`."""
    figures = gathered.meeting_figures(found_online)
    text = screened(text, figures, where="a meeting chat answer")
    if not text:
        return NOT_SAYABLE
    note = f" {MORE_SOON}" if more_soon else _sources_note(text, cited, used)
    return fit_chat(text, MEETING_ANSWER_CHARS - len(note)) + note


_MAX_NOTED_MATERIALS = 2
_MAX_NOTED_NAME = 60


def _sources_note(text: str, cited: Sequence[Passage], used: Sequence[WebSource]) -> str:
    """ " (pricing.pdf, page 3; Web: rbi.org.in)": what a chat answer rests on that it doesn't
    already name, so anyone in the call can find it. The prompt asks the model to name its
    source, but the guardrails may drop the sentence that did."""
    folded = text.casefold()
    places: dict[str, None] = {}
    for passage in cited:
        name = passage.filename
        if name.casefold() in folded:
            continue
        if len(name) > _MAX_NOTED_NAME:
            name = name[: _MAX_NOTED_NAME - 1] + "…"
        places[f"{name}, {passage.location}" if passage.location else name] = None
    parts = list(places)[:_MAX_NOTED_MATERIALS]
    sites = [s.domain for s in used if s.domain and s.domain not in text]
    if sites:
        parts.append(f"Web: {', '.join(dict.fromkeys(sites))}")
    return f" ({'; '.join(parts)})" if parts else ""
