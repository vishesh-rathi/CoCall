"""The floor on a clock the test moves. Waiting is woken by the floor changing, so with a pause
told as already `QUIET_S` long, a waiter is freed the moment it is told, with no real time
passing. Only giving up and the floor's own timed wait for a gap take real time, each with wide
margins."""

import asyncio

import pytest

from app.speech.model import loop_seconds
from app.voice.floor import Floor
from tests.fakes.clock import FakeClock

QUIET_S = 0.7
"""How quiet someone has been by the time their pause is told."""


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def floor(clock: FakeClock) -> Floor:
    return Floor(quiet_when_told_s=QUIET_S, clock=clock)


async def turns() -> None:
    """Let every task that can run, run."""
    for _ in range(5):
        await asyncio.sleep(0)


async def test_an_empty_floor_is_free_at_once(floor: Floor) -> None:
    assert await floor.wait_free(0.3, within_s=0.01)


def test_the_gap_is_counted_from_when_the_last_speaker_went_quiet(
    floor: Floor, clock: FakeClock
) -> None:
    floor.began("priya")
    floor.began("ben")
    floor.paused("priya")
    assert floor.held
    assert not floor.free(0.0)

    floor.paused("ben")  # quiet for QUIET_S already

    assert floor.free(QUIET_S)
    assert not floor.free(QUIET_S + 0.1)
    clock.advance(0.1)
    assert floor.free(QUIET_S + 0.1)


def test_someone_lost_is_quiet_from_now(floor: Floor, clock: FakeClock) -> None:
    floor.began("priya")
    floor.lost("priya")

    assert floor.free(0.0)
    assert not floor.free(0.1)
    clock.advance(0.1)
    assert floor.free(0.1)


async def test_a_waiter_is_held_while_anyone_speaks_and_freed_when_the_last_pauses(
    floor: Floor,
) -> None:
    floor.began("priya")
    floor.began("ben")
    waiting = asyncio.create_task(floor.wait_free(QUIET_S, within_s=60))
    await turns()

    floor.paused("priya")
    await turns()
    assert not waiting.done()

    floor.paused("ben")
    assert await asyncio.wait_for(waiting, 1)


async def test_every_waiter_is_freed_together(floor: Floor) -> None:
    floor.began("priya")
    waiters = [asyncio.create_task(floor.wait_free(QUIET_S, within_s=60)) for _ in range(2)]
    await turns()

    floor.paused("priya")

    assert await asyncio.wait_for(asyncio.gather(*waiters), 1) == [True, True]


async def test_someone_beginning_after_a_clear_holds_a_waiter_again(floor: Floor) -> None:
    floor.began("priya")
    waiting = asyncio.create_task(floor.wait_free(0.5, within_s=60))
    await turns()

    floor.clear()  # quiet from now: not yet the gap
    floor.began("ben")
    await turns()
    assert not waiting.done()

    floor.paused("ben")
    assert await asyncio.wait_for(waiting, 1)


async def test_someone_keeping_the_floor_past_the_wait_gives_up() -> None:
    floor = Floor()
    floor.began("priya")

    assert not await floor.wait_free(0.0, within_s=0.05)


async def test_no_time_to_wait_gives_up_at_once(floor: Floor) -> None:
    floor.began("priya")

    assert not await asyncio.wait_for(floor.wait_free(0.0, within_s=0.0), 1)


async def test_on_the_loops_clock_a_waiter_is_freed_once_the_gap_has_passed() -> None:
    """The one test on real time: the floor's own timed wait for a gap still to come."""
    gap_s = 0.05
    floor = Floor()
    floor.began("priya")
    floor.paused("priya")
    assert not floor.free(gap_s)
    started = loop_seconds()

    assert await floor.wait_free(gap_s, within_s=0.9)
    assert gap_s <= loop_seconds() - started < 0.5


async def test_a_pause_told_late_counts_the_quiet_already_heard(floor: Floor) -> None:
    floor.began("priya")
    floor.paused("priya")

    assert floor.free(0.3)


async def test_a_pause_of_someone_not_speaking_changes_nothing_and_clear_frees_it(
    floor: Floor,
) -> None:
    floor.paused("nobody")
    assert floor.free(10.0)
    floor.began("priya")
    floor.clear()

    assert not floor.held
    assert floor.free(0.0)
    assert not floor.free(0.5)  # quiet from now, not from a pause already heard


async def test_a_source_s_clear_frees_only_those_it_heard(floor: Floor) -> None:
    floor.began("priya", source="old connection")
    floor.began("priya", source="new connection")

    floor.clear(source="old connection")

    assert floor.held
