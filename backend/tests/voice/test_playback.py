"""Playback on its own: what counts as sent and heard, and how long it waits to be told."""

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.speech.model import BYTES_PER_SAMPLE
from app.voice import playback as playback_module
from app.voice.page import PageReport, ReportKind
from app.voice.playback import Playback, Segment

T0 = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SAMPLES = 100
"""In each segment: a few ms, so waiting for one is waiting for the grace."""


@dataclass
class Page:
    there: bool = True
    played: list[tuple[int, bytes]] = field(default_factory=list[tuple[int, bytes]])

    async def play(self, meeting_id: object, segment: int, pcm: bytes) -> bool:
        if self.there:
            self.played.append((segment, pcm))
        return self.there


@dataclass
class Hold:
    held: bool = False
    resumes: int = 0


def playing_on(page: Page) -> Playback:
    return Playback(page, uuid4())  # type: ignore[arg-type]


async def sent(playback: Playback, number: int, text: str, *, whole: bool = True) -> Segment:
    segment = Segment(number, text)
    playback.add(segment)
    assert await playback.send(segment, bytes(SAMPLES * BYTES_PER_SAMPLE))
    segment.sent_all = whole
    return segment


def report(
    playback: Playback,
    kind: ReportKind,
    segment: int | None = None,
    samples: int | None = None,
    *,
    at: datetime = T0,
) -> None:
    playback.report(PageReport(kind, segment, samples), at)


async def still_waiting(waiting: asyncio.Task[None], seconds: float) -> bool:
    done, _ = await asyncio.wait({waiting}, timeout=seconds)
    return not done


async def finishes(waiting: Awaitable[None]) -> None:
    await asyncio.wait_for(waiting, 1)


@pytest.fixture
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(playback_module, "_HEARD_GRACE_S", 0.05)
    monkeypatch.setattr(playback_module, "_STOP_REPORT_S", 0.05)


async def test_only_what_reached_the_page_counts_as_sent() -> None:
    page = Page(there=False)
    playback = playing_on(page)
    segment = Segment(1, "Two weeks.")
    playback.add(segment)

    assert not await playback.send(segment, bytes(8))
    assert not playback.any_sent

    page.there = True
    assert await playback.send(segment, bytes(8))
    assert playback.any_sent
    assert segment.sent == 8 // BYTES_PER_SAMPLE
    assert page.played == [(1, bytes(8))]


async def test_an_answer_heard_in_full_is_all_its_text_without_the_phrases() -> None:
    playback = playing_on(Page())
    for number, text in enumerate(["", "Two weeks.", "Then we go live."]):
        await sent(playback, number, text)
        report(playback, "drained", number, SAMPLES)

    assert playback.heard_text() == "Two weeks. Then we go live."
    assert playback.sentences_heard_whole == 2


async def test_the_sentence_cut_off_is_trimmed_to_the_words_heard() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    await sent(playback, 2, "Then we go live.")
    await sent(playback, 3, "Any questions?")
    report(playback, "drained", 1, SAMPLES)
    report(playback, "stopped", 2, SAMPLES // 2)

    assert playback.heard_text() == "Two weeks. Then we"
    assert playback.sentences_heard_whole == 1


async def test_nothing_from_a_sentence_never_fully_sent_counts_as_said() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    await sent(playback, 2, "We refund everything", whole=False)
    report(playback, "drained", 1, SAMPLES)
    report(playback, "drained", 2, SAMPLES)

    assert playback.heard_text() == "Two weeks."
    assert playback.sentences_heard_whole == 1


async def test_a_late_report_never_takes_back_what_was_heard() -> None:
    playback = playing_on(Page())
    segment = await sent(playback, 1, "Two weeks.")
    report(playback, "drained", 1, SAMPLES)
    report(playback, "paused", 1, SAMPLES // 2)

    assert segment.heard == SAMPLES


async def test_a_report_on_a_segment_not_its_own_changes_nothing() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    report(playback, "playing", 7)
    report(playback, "drained", 7, SAMPLES)

    assert playback.started_at is None
    assert playback.first_heard_at is None
    assert playback.last_heard_at is None
    assert playback.heard_text() == ""


async def test_it_started_when_its_first_segment_first_played() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    await sent(playback, 2, "Then we go live.")
    later = T0 + timedelta(seconds=5)
    report(playback, "playing", 1, at=T0)
    first_heard = playback.first_heard_at
    report(playback, "playing", 1, at=later)  # Resumed after a pause.
    report(playback, "playing", 2, at=later)
    report(playback, "drained", 2, SAMPLES, at=later)

    assert playback.started_at == T0
    assert first_heard is not None
    assert playback.first_heard_at == first_heard
    assert playback.last_heard_at == later


async def test_waiting_to_be_heard_ends_with_the_last_segment() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    await sent(playback, 2, "Then we go live.")
    waiting = asyncio.create_task(playback.wait_until_heard(Hold()))

    report(playback, "drained", 1, SAMPLES)
    assert await still_waiting(waiting, 0.02)
    report(playback, "drained", 2, SAMPLES)
    await finishes(waiting)


@pytest.mark.usefixtures("short_waits")
async def test_a_page_that_stops_reporting_is_not_waited_for_for_ever() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")

    await finishes(playback.wait_until_heard(Hold()))

    assert playback.heard_text() == ""


@pytest.mark.usefixtures("short_waits")
async def test_a_held_page_is_waited_for_however_long_it_is_held() -> None:
    playback = playing_on(Page())
    await sent(playback, 1, "Two weeks.")
    hold = Hold(held=True)
    waiting = asyncio.create_task(playback.wait_until_heard(hold))

    assert await still_waiting(waiting, 0.3)
    hold.held = False
    await finishes(waiting)


@pytest.mark.usefixtures("short_waits")
async def test_waiting_for_a_stop_ends_with_its_report_or_after_a_while() -> None:
    unanswered = playing_on(Page())
    await finishes(unanswered.wait_for_stop_report())
    assert unanswered.silenced_at is None

    stopped = playing_on(Page())
    report(stopped, "stopped")  # Nothing was playing, so it names no segment.
    await finishes(stopped.wait_for_stop_report())
    assert stopped.silenced_at is not None


async def test_a_pause_is_not_taken_for_the_stop() -> None:
    playback = playing_on(Page())
    waiting = asyncio.create_task(playback.wait_for_stop_report())
    report(playback, "paused")
    assert await still_waiting(waiting, 0.02)

    report(playback, "stopped")
    await finishes(waiting)
