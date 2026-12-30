"""Exports bounded in cost (security review F2): the same export again costs no model pass,
and a meeting gets only so many model passes a minute."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import anyio
import pytest
from pydantic import BaseModel

from app.export import ExportLimits, Exports, TooManyExportsError, TranscriptExport
from app.llm import ModelError
from app.transcript.model import MeetingId, Script, Transcript
from tests.export.conftest import ASHA, BEN, DETAILS, EXPORTED_AT, options, said, transcript
from tests.export.fake_model import FakeCleaningModel

MEETING = uuid4()
CALL = transcript(said(ASHA, 0, "Um, pricing first."), said(BEN, 30, "Uh, sure."))


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class SlowModel(FakeCleaningModel):
    """Cleans as the fake does, after a pause, or fails while `failing`."""

    failing = False
    pause: anyio.Event | None = None

    async def answer[T: BaseModel](
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: type[T],
        max_output_tokens: int,
        context: str | None = None,
    ) -> T:
        if self.pause:
            await self.pause.wait()
        else:
            await anyio.sleep(0.02)
        if self.failing:
            raise ModelError("OpenRouter request failed: overloaded")
        return await super().answer(
            task=task,
            system=system,
            prompt=prompt,
            schema=schema,
            max_output_tokens=max_output_tokens,
        )


async def export(
    exports: Exports,
    stored: Transcript = CALL,
    *,
    meeting_id: MeetingId | None = None,
    translation: bool = False,
    later: timedelta = timedelta(0),
) -> TranscriptExport:
    return await exports.prepare(
        meeting_id or MEETING,
        stored,
        DETAILS,
        options(Script.NATIVE, translation=translation),
        exported_at=EXPORTED_AT + later,
    )


async def test_the_same_export_again_is_served_without_a_model_pass_as_of_now() -> None:
    model = SlowModel()
    exports = Exports(model)
    first = await export(exports)
    ended = replace(DETAILS, ended_at=EXPORTED_AT)

    again = await exports.prepare(
        MEETING,
        CALL,
        ended,
        options(Script.NATIVE),
        exported_at=EXPORTED_AT + timedelta(minutes=5),
    )

    assert len(model.prompts) == 1
    assert again.entries == first.entries
    assert again.details == ended
    assert again.exported_at == EXPORTED_AT + timedelta(minutes=5)


async def test_other_options_another_line_or_another_meeting_make_a_new_export() -> None:
    model = SlowModel()
    exports = Exports(model)
    await export(exports)

    await export(exports, translation=True)
    longer = await export(exports, transcript(*CALL.utterances, said(ASHA, 60, "Done.")))
    await export(exports, meeting_id=uuid4())

    assert len(model.prompts) == 4
    assert [e.texts[Script.NATIVE] for e in longer.entries][-1] == "Done."


async def test_a_meeting_past_its_exports_a_minute_is_refused_but_still_gets_one_kept() -> None:
    clock = Clock()
    model = SlowModel()
    exports = Exports(model, ExportLimits(per_minute=2), clock=clock)
    await export(exports)
    await export(exports, translation=True)

    with pytest.raises(TooManyExportsError) as refused:
        await export(exports, transcript(said(BEN, 0, "Something new.")))
    kept = await export(exports)
    await export(exports, meeting_id=uuid4())
    clock.now += 61
    await export(exports, transcript(said(BEN, 0, "Something new.")))

    assert 0 < refused.value.retry_after_s <= 60
    assert kept.entries
    assert len(model.prompts) == 4


async def test_an_export_is_kept_only_for_a_while() -> None:
    clock = Clock()
    model = SlowModel()
    exports = Exports(model, ExportLimits(kept_for_s=600), clock=clock)
    await export(exports)

    clock.now += 599
    await export(exports)
    clock.now += 2
    await export(exports)

    assert len(model.prompts) == 2


async def test_only_the_most_recently_used_exports_are_kept() -> None:
    model = SlowModel()
    exports = Exports(model, ExportLimits(kept=1))
    await export(exports)
    await export(exports, translation=True)

    await export(exports)

    assert len(model.prompts) == 3


async def test_clicks_at_the_same_moment_make_one_model_pass() -> None:
    model = SlowModel()
    exports = Exports(model)

    async with anyio.create_task_group() as group:
        for _ in range(4):
            group.start_soon(export, exports)

    assert len(model.prompts) == 1


async def test_a_failed_export_is_not_kept() -> None:
    model = SlowModel()
    model.failing = True
    exports = Exports(model)
    with pytest.raises(ModelError):
        await export(exports)

    model.failing = False
    await export(exports)
    await export(exports)

    assert len(model.prompts) == 1


async def test_cancelling_a_waiter_keeps_the_in_progress_export_shared() -> None:
    model = SlowModel()
    model.pause = anyio.Event()
    exports = Exports(model)
    async with anyio.create_task_group() as group:
        group.start_soon(export, exports)
        await anyio.wait_all_tasks_blocked()
        async with anyio.create_task_group() as waiter:
            waiter.start_soon(export, exports)
            await anyio.wait_all_tasks_blocked()
            waiter.cancel_scope.cancel()
        group.start_soon(export, exports)
        await anyio.wait_all_tasks_blocked()
        model.pause.set()

    assert len(model.prompts) == 1


async def test_an_export_made_only_in_part_is_not_kept() -> None:
    class HalfDown(SlowModel):
        async def answer[T: BaseModel](
            self,
            *,
            task: str,
            system: str,
            prompt: str,
            schema: type[T],
            max_output_tokens: int,
            context: str | None = None,
        ) -> T:
            self.failing = down and "line 0." not in prompt
            return await super().answer(
                task=task,
                system=system,
                prompt=prompt,
                schema=schema,
                max_output_tokens=max_output_tokens,
            )

    down = True
    call = transcript(*(said(ASHA, i, f"line {i}. " + "haan " * 100) for i in range(20)))
    exports = Exports(HalfDown())
    partly = await export(exports, call)
    down = False
    whole = await export(exports, call)

    assert (partly.uncleaned > 0, whole.uncleaned) == (True, 0)
