"""Invocations in meeting chat: `@CoCall <question>` from anyone in the call, answered in chat.

Answers draw only on the Transcript and Shareable Materials (the meeting audience). Anyone in the
call can invoke the Agent, the other company included, so how often it answers is limited per
meeting and per sender: past that, questions are ignored and the meeting is told so once a
minute, so chat can never run up the model bill. Only a few questions per meeting are answered
at once; others asked meanwhile wait their turn, and answers that overlap name their asker. The
host's team can mute chat answers for a meeting (security review F5): the Agent then ignores
`@CoCall` until unmuted.
"""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Protocol, Self

from app.answers import Answers
from app.bridge import CHAT_LIMIT, ChatMessage
from app.core import tracing
from app.core.chat import TOO_MANY_QUESTIONS, addressed_to, fit_chat
from app.core.lifetimes import MeetingLifetimes, Mute
from app.core.rate_limit import RateLimiter
from app.materials import Audience
from app.transcript.model import MeetingId, Participant

log = logging.getLogger(__name__)

_ADDRESSED = re.compile(
    r"^\s*(?:(?:hey+|hi+|hello|ok|okay|arre|arey)[\s,!.]+)?"
    r"@\s*co\s*-?\s*call\b[\s,:;.\-\u2013\u2014]*(?P<question>.*)$",
    re.I | re.S,
)
COULDNT_ANSWER = "Sorry, I couldn't answer that just now. Please ask again in a moment."
HOW_TO_ASK = "Ask me after @CoCall, for example: @CoCall what did we agree on pricing?"
LOOKING_IT_UP = "Let me look that up online."
"""Posted before an answer that searches the web first (ADR 0016)."""


def question_in(text: str) -> str | None:
    """The question if `text` invokes the Agent (starts with @CoCall, or a greeting and then
    @CoCall, as aloud), else None."""
    match = _ADDRESSED.match(text)
    return match["question"].strip() if match else None


_MINUTE_S = 60.0


@dataclass(frozen=True, slots=True)
class InvocationLimits:
    per_meeting_per_minute: int
    """`INVOCATIONS_PER_MINUTE`, so chat can't run up the bill."""
    per_sender_per_minute: int
    max_concurrent: int = 2
    """`@CoCall` questions answered at once per meeting; others wait."""


@dataclass(frozen=True, slots=True)
class InvocationRates:
    """Each meeting's and each sender's Invocations in the last minute, chat and spoken alike."""

    per_meeting: RateLimiter
    per_sender: RateLimiter
    """Keyed by (meeting, participant key)."""
    notices: RateLimiter
    """How often a meeting is told it is over them."""

    @classmethod
    def of(cls, limits: InvocationLimits) -> Self:
        return cls(
            RateLimiter(limits.per_meeting_per_minute, _MINUTE_S),
            RateLimiter(limits.per_sender_per_minute, _MINUTE_S),
            RateLimiter(1, _MINUTE_S),
        )


class MeetingChat(Protocol):
    """Posting in a meeting's chat: `meetings.Meetings` through the bridge."""

    async def post_in_chat(self, meeting_id: MeetingId, message: str) -> None: ...


class _Answering:
    """One meeting's questions being answered or waiting their turn."""

    def __init__(self, at_once: int) -> None:
        self.turns = asyncio.Semaphore(at_once)
        self.open = 0
        self.asked = 0
        """How many were ever asked while any was open, to tell whether two overlapped."""


class ChatInvocations:
    def __init__(
        self,
        answers: Answers,
        chat: MeetingChat,
        limits: InvocationLimits,
        rates: InvocationRates | None = None,
        *,
        lifetimes: MeetingLifetimes,
    ) -> None:
        """`rates` are shared with spoken Invocations, so the limits count both; `lifetimes`
        keeps the chat mute for the meeting's life."""
        self._answers = answers
        self._chat = chat
        self._limits = limits
        self._rates = rates or InvocationRates.of(limits)
        self._answering: dict[MeetingId, _Answering] = {}
        self._lifetimes = lifetimes

    def mute(self, meeting_id: MeetingId, muted: bool) -> None:
        """Muted, the Agent ignores `@CoCall` in the meeting's chat until unmuted; an answer
        already on its way is still posted. `Meetings.changing_mutes` keeps it across a restart."""
        self._lifetimes.mute(meeting_id, Mute.CHAT, muted)

    def is_muted(self, meeting_id: MeetingId) -> bool:
        return self._lifetimes.is_muted(meeting_id, Mute.CHAT)

    async def handle(self, meeting_id: MeetingId, message: ChatMessage) -> None:
        """Answer the message in chat if it is an Invocation within the limits; ignore it
        otherwise."""
        question = question_in(message.text)
        if question is None or not await self._admitted(meeting_id, message):
            return
        log.info("Invocation in meeting %s", meeting_id)
        answering = self._answering.setdefault(meeting_id, _Answering(self._limits.max_concurrent))
        others_open = answering.open > 0
        answering.open += 1
        answering.asked += 1
        asked = answering.asked
        try:
            async with answering.turns:
                if self.is_muted(meeting_id) or self._lifetimes.is_over(meeting_id):
                    return  # while it waited
                await self._answer(
                    meeting_id,
                    question,
                    message.sender,
                    overlapped=lambda: others_open or answering.asked != asked,
                )
        finally:
            answering.open -= 1
            if not answering.open:
                self._answering.pop(meeting_id, None)

    async def _answer(
        self,
        meeting_id: MeetingId,
        question: str,
        sender: Participant,
        *,
        overlapped: Callable[[], bool],
    ) -> None:
        with tracing.operation("answer-in-chat", meeting_id=meeting_id, input=question) as traced:
            reply = await self._reply(meeting_id, question, sender)
            traced.output(reply)
        if overlapped():
            # Several people are waiting, and answers come in the order they are ready.
            reply = fit_chat(addressed_to(sender.name, reply), CHAT_LIMIT)
        try:
            await self._chat.post_in_chat(meeting_id, reply)
        except Exception:
            log.exception("Couldn't post an answer in meeting %s's chat", meeting_id)

    async def _say_looking_up(self, meeting_id: MeetingId) -> None:
        try:
            await self._chat.post_in_chat(meeting_id, LOOKING_IT_UP)
        except Exception:
            log.warning(
                "Couldn't say in meeting %s's chat that a lookup is on", meeting_id, exc_info=True
            )

    async def _admitted(self, meeting_id: MeetingId, message: ChatMessage) -> bool:
        if self.is_muted(meeting_id):
            log.info("Ignored an Invocation in meeting %s: chat answers are muted", meeting_id)
            return False
        sender = (meeting_id, message.sender.key)
        if not self._rates.per_sender.try_acquire(sender):
            log.warning("Ignored an Invocation in meeting %s: one sender is flooding", meeting_id)
            await self._say_too_many(meeting_id)
            return False
        if not self._rates.per_meeting.try_acquire(meeting_id):
            log.warning("Ignored an Invocation in meeting %s: over its rate", meeting_id)
            await self._say_too_many(meeting_id)
            return False
        return True

    async def _say_too_many(self, meeting_id: MeetingId) -> None:
        """Silence reads as broken, so say why, once in a while."""
        if not self._rates.notices.try_acquire(meeting_id):
            return
        try:
            await self._chat.post_in_chat(meeting_id, TOO_MANY_QUESTIONS)
        except Exception:
            log.warning("Couldn't say meeting %s is over its limit", meeting_id, exc_info=True)

    async def _reply(self, meeting_id: MeetingId, question: str, sender: Participant) -> str:
        if not question:
            return HOW_TO_ASK
        try:
            answer = await self._answers.answer(
                meeting_id,
                question,
                Audience.MEETING,
                asked_by=sender.name,
                asker=sender.key,
                on_searching=partial(self._say_looking_up, meeting_id),
            )
        except Exception:
            # Whatever failed (model, database), the asker hears back rather than nothing.
            log.exception("Couldn't answer an Invocation in meeting %s", meeting_id)
            return COULDNT_ANSWER
        if question_in(answer.text) is not None:
            # Echoing the mention would read as a new Invocation when chat is relayed back.
            return answer.text.lstrip("@ ")
        return answer.text
