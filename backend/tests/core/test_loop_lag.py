"""How late the event loop runs, sampled while a meeting is live (ADR 0023)."""

import logging
import time

import anyio
import pytest

from app.core.loop_lag import sample_loop_lag


async def test_lag_is_logged_once_a_window_while_a_meeting_is_live(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.core.loop_lag")

    with anyio.move_on_after(0.35):
        await sample_loop_lag(lambda: True, every_s=0.01, report_every_s=0.1)

    reports = [r for r in caplog.records if "Event loop lag" in r.getMessage()]
    assert 2 <= len(reports) <= 4
    assert "p99" in reports[0].getMessage()


async def test_nothing_is_logged_while_no_meeting_is_live(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.core.loop_lag")

    with anyio.move_on_after(0.25):
        await sample_loop_lag(lambda: False, every_s=0.01, report_every_s=0.1)

    assert not [r for r in caplog.records if "Event loop lag" in r.getMessage()]


async def test_a_held_loop_shows_as_lag(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.core.loop_lag")

    async def hold() -> None:
        await anyio.sleep(0.02)
        time.sleep(0.05)  # noqa: ASYNC251 -- what a slow synchronous call does to the loop

    with anyio.move_on_after(0.15):
        async with anyio.create_task_group() as group:
            group.start_soon(hold)
            await sample_loop_lag(lambda: True, every_s=0.01, report_every_s=0.1)

    [report, *_] = [r for r in caplog.records if "Event loop lag" in r.getMessage()]
    assert report.args is not None
    assert float(report.args[1]) >= 30  # p99, in ms  # pyright: ignore[reportArgumentType, reportIndexIssue]
