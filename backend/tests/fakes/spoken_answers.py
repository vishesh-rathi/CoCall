"""`voice.answering.SpokenAnswers`, standing in for `Answers.spoken`."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from app.core.chat import SpokenReply
from app.llm import ModelError
from app.transcript.model import MeetingId


class Answering:
    """`Answers.spoken`, scripted: every question is answered with `deltas`."""

    def __init__(
        self,
        *deltas: str,
        fail_before: bool = False,
        fail_after: int | None = None,
        delay_s: float = 0.0,
        searching_s: float | None = None,
        between_s: float = 0.0,
    ) -> None:
        """With `searching_s`, the answer looks something up on the web first, for that long.
        `between_s` passes before each delta but the first."""
        self.deltas = deltas
        self.fail_before = fail_before
        self.fail_after = fail_after
        self.delay_s = delay_s
        self.searching_s = searching_s
        self.between_s = between_s
        self.shareable = True
        """What `may_share` answers from now on."""
        self.asked: list[dict[str, object]] = []
        self.got_ready_for: list[MeetingId] = []

    async def get_ready(self, meeting_id: MeetingId) -> None:
        self.got_ready_for.append(meeting_id)

    async def spoken(
        self,
        meeting_id: MeetingId,
        question: str,
        *,
        asked_by: str,
        asker: str | None = None,
        language: str | None,
        max_chars: int,
        on_searching: Callable[[], Awaitable[None]] | None = None,
    ) -> SpokenReply:
        self.asked.append({"question": question, "asked_by": asked_by, "language": language})
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.fail_before:
            raise ModelError("overloaded")
        return SpokenReply(self._stream(on_searching), self._may_share)

    async def _may_share(self) -> bool:
        return self.shareable

    async def _stream(
        self, on_searching: Callable[[], Awaitable[None]] | None
    ) -> AsyncIterator[str]:
        if self.searching_s is not None:
            assert on_searching is not None
            await on_searching()
            await asyncio.sleep(self.searching_s)
        for n, delta in enumerate(self.deltas):
            if n == self.fail_after:
                raise ModelError("broke off")
            if n and self.between_s:
                await asyncio.sleep(self.between_s)
            yield delta
