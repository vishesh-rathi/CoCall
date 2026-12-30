"""The real `VoiceAnswers`, `VoicePages` and floor around faked Bulbul, page and chat: what
the spoken-answer tests drive."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import anyio

from app.core.lifetimes import MeetingLifetimes
from app.core.rate_limit import RateLimiter
from app.transcript.model import MeetingId, Participant, Utterance
from app.voice import VoiceInvocation
from app.voice.answering import AnswerTiming, VoiceAnswers
from app.voice.floor import Floor
from app.voice.page import PageReport, VoicePages
from app.voice.phrases import Phrases
from tests.fakes.chat import FakeChat
from tests.fakes.page_socket import FakePage
from tests.fakes.spoken_answers import Answering
from tests.fakes.synthesis import FakeBulbul
from tests.waiting import until

MEETING = uuid4()
ASHA = Participant("1", "Asha")
RAVI = Participant("2", "Ravi")
T0 = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
TIMING = AnswerTiming(
    max_chars=400,
    floor_gap_s=0.05,
    floor_wait_s=0.3,
    queue_max_s=2.0,
)


class NoDisclaimer(Phrases):
    def disclaimer(self, language: str | None) -> bytes | None:
        return None


@dataclass
class Rig:
    voice: VoiceAnswers
    page: FakePage
    bulbul: FakeBulbul
    chat: FakeChat
    floor: Floor
    recorded: list[Utterance]
    phrases: Phrases
    serving: asyncio.Task[None]
    lifetimes: MeetingLifetimes

    async def ask(self, question: str = "what about delivery?", **kw: object) -> None:
        await self.voice.handle(invocation(question, **kw))  # pyright: ignore[reportArgumentType]


def invocation(
    question: str, *, who: Participant = ASHA, language: str | None = "en-IN"
) -> VoiceInvocation:
    return VoiceInvocation(MEETING, who, question, language, T0)


@asynccontextmanager
async def rig(
    answering: Answering,
    *,
    bulbul: FakeBulbul | None = None,
    page: FakePage | None = None,
    timing: AnswerTiming = TIMING,
    per_meeting: RateLimiter | None = None,
    notices: RateLimiter | None = None,
    phrases_ready: bool = True,
    disclaimer: bool = False,
    store: Callable[[Utterance], Awaitable[None]] | None = None,
) -> AsyncGenerator[Rig]:
    """Without `disclaimer`, the AI reminder after the first answer is left out, so each test
    sees only what it is about. `store` runs before each Utterance counts as recorded."""
    bulbul = bulbul or FakeBulbul()
    page = page or FakePage()
    chat = FakeChat()
    floor = Floor()
    recorded: list[Utterance] = []
    lifetimes = MeetingLifetimes()
    async with anyio.create_task_group() as background:
        phrases = (Phrases if disclaimer else NoDisclaimer)(bulbul.synthesize, background)
        holder: list[VoiceAnswers] = []

        async def on_report(meeting_id: MeetingId, report: PageReport) -> None:
            await holder[0].on_report(meeting_id, report)

        async def record(utterance: Utterance) -> None:
            if store is not None:
                await store(utterance)
            recorded.append(utterance)

        pages = VoicePages(on_report=on_report, lifetimes=lifetimes)
        voice = VoiceAnswers(
            answers=answering,
            tts=bulbul,
            pages=pages,
            chat=chat,
            record=record,
            floor=lambda _m: floor,
            phrases=phrases,
            timing=timing,
            per_meeting=per_meeting or RateLimiter(10, 60.0),
            notices=notices,
            now=lambda: datetime.now(UTC),
            lifetimes=lifetimes,
        )
        holder.append(voice)
        if phrases_ready:
            for language in ("en-IN", "hi-IN"):
                phrases.prepare(language)
                await until(lambda code=language: phrases.searching(code) is not None)
        serving = asyncio.create_task(pages.serve(MEETING, page))
        await asyncio.sleep(0)
        try:
            yield Rig(voice, page, bulbul, chat, floor, recorded, phrases, serving, lifetimes)
        finally:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)
            background.cancel_scope.cancel()
